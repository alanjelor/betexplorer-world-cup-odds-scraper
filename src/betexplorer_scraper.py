import re
import time
import random
import argparse
import importlib.util
from pathlib import Path
from datetime import datetime, date, timedelta
from statistics import mean


import pandas as pd
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from config import CONFIG


# ==========================================================
# UTILIDADES
# ==========================================================

def sleep_random(config=CONFIG):
    time.sleep(random.uniform(config["min_delay"], config["max_delay"]))

def soft_wait_networkidle(page, timeout=8000):
    """
    BetExplorer a veces deja conexiones abiertas.
    No queremos que el scraper truene solo por networkidle.
    """
    try:
        page.wait_for_load_state("networkidle", timeout=timeout)
    except Exception:
        pass    

def load_market_page(page, match_url, market_hash, config):
    """
    Carga el mercado desde cero para evitar que BetExplorer
    se quede con la tabla anterior al cambiar solo el hash.
    """

    clean_url = match_url.rstrip("/") + f"/#{market_hash}"

    page.goto("about:blank", wait_until="domcontentloaded", timeout=45000)
    page.goto(clean_url, wait_until="domcontentloaded", timeout=45000)
    soft_wait_networkidle(page)

    time.sleep(1.5)
    activate_market(page, market_hash)
    time.sleep(1.5)

def normalize_text(value):
    if value is None:
        return ""
    value = str(value).strip().lower()
    value = re.sub(r"\s+", " ", value)
    return value


def normalize_bookmaker(value):
    value = normalize_text(value)
    value = value.replace(" ", "")
    value = value.replace("-", "")
    value = value.replace("_", "")
    return value


def to_float(value):
    if value is None:
        return None
    value = str(value).strip().replace(",", ".")
    try:
        return float(value)
    except ValueError:
        return None


def extract_decimal_numbers(text):
    if not text:
        return []
    nums = re.findall(r"\b\d+\.\d+\b", text.replace(",", "."))
    return [float(x) for x in nums]


def parse_date_ddmmyyyy(text):
    """
    Convierte fechas de BetExplorer a YYYY-MM-DD.
    Soporta:
      - 15.07.2018
      - 21.06.
      - Today
      - Yesterday
    """

    if not text:
        return None

    text_str = str(text)

    today = date.today()

    if re.search(r"\bToday\b", text_str, flags=re.IGNORECASE):
        return today.strftime("%Y-%m-%d")

    if re.search(r"\bYesterday\b", text_str, flags=re.IGNORECASE):
        return (today - timedelta(days=1)).strftime("%Y-%m-%d")

    # Formato completo: 15.07.2018
    m = re.search(r"\b(\d{2})\.(\d{2})\.(\d{4})\b", text_str)
    if m:
        dd, mm, yyyy = m.groups()
        return f"{yyyy}-{mm}-{dd}"

    # Formato corto de torneos actuales: 21.06.
    # Usa el año actual del sistema.
    m = re.search(r"\b(\d{2})\.(\d{2})\.\b", text_str)
    if m:
        dd, mm = m.groups()
        yyyy = today.year
        return f"{yyyy}-{mm}-{dd}"

    return None


def parse_score_from_text(text):
    """
    Busca marcador tipo 4:2, 1:2 AfP, 2:1 AET.

    Importante:
    - Evita confundir horarios tipo 03:00, 18:00, 21:00 con marcadores.
    - Acepta marcadores reales tipo 0:0, 1:0, 3:2, 10:0.
    """
    if not text:
        return None, None, None

    # Marcador válido:
    # - 0:0
    # - 1:0
    # - 2:1
    # - 10:0
    #
    # Pero NO:
    # - 03:00
    # - 18:00
    # - 21:30
    score_pattern = r"\b(0|[1-9]\d?)\s*:\s*(0|[1-9]\d?)\b\s*(AET|AfP|Pen\.?|pen\.?)?"

    candidates = list(re.finditer(score_pattern, str(text)))

    if not candidates:
        return None, None, None

    # Preferimos un candidato que no parezca hora.
    for m in candidates:
        raw = m.group(0).strip()

        # Si el bloque completo parece horario HH:MM, lo saltamos.
        if re.fullmatch(r"\d{1,2}:\d{2}", raw):
            continue

        home = int(m.group(1))
        away = int(m.group(2))
        note = m.group(3) if m.group(3) else None
        return home, away, note

    return None, None, None


def parse_period_scores(text):
    """
    Para textos tipo:
    (2:1, 2:1)
    (0:1, 1:0, 1:0)
    Intenta regresar goles por periodo.
    """
    if not text:
        return []

    period_block = re.search(r"\(([^)]+)\)", text)
    if not period_block:
        return []

    inside = period_block.group(1)
    parts = [p.strip() for p in inside.split(",")]

    periods = []
    for p in parts:
        m = re.search(r"(\d+)\s*:\s*(\d+)", p)
        if m:
            periods.append((int(m.group(1)), int(m.group(2))))

    return periods


def safe_mean(values):
    clean = [v for v in values if v is not None]
    if not clean:
        return None
    return round(mean(clean), 4)


def build_results_urls(config):
    base = (
        f"https://www.betexplorer.com/"
        f"{config['sport']}/{config['country_slug']}/{config['tournament_slug']}/results/"
    )

    if not config["stages"]:
        return [{"stage_name": "All", "url": base}]

    urls = []
    for stage_name, stage_id in config["stages"].items():
        urls.append({
            "stage_name": stage_name,
            "url": f"{base}?stage={stage_id}",
        })

    return urls


def date_in_range(date_str, start_date, end_date):
    if not date_str:
        return True

    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    end = datetime.strptime(end_date, "%Y-%m-%d").date()

    return start <= d <= end


def save_debug(page, name, config=CONFIG):
    if not config["debug"]:
        return

    debug_dir = Path(config["debug_dir"])
    debug_dir.mkdir(parents=True, exist_ok=True)

    clean_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", name)[:120]

    try:
        html = page.content()
        (debug_dir / f"{clean_name}.html").write_text(html, encoding="utf-8")
    except Exception:
        pass

    try:
        page.screenshot(path=str(debug_dir / f"{clean_name}.png"), full_page=True)
    except Exception:
        pass


# ==========================================================
# EXTRACCIÓN DE PARTIDOS DESDE RESULTS
# ==========================================================

def extract_matches_from_results_page(page, stage_name, config):
    """
    Lee la página de resultados y extrae:
    fecha, fase/round, local, visitante, marcador, url.

    Mejora para torneos actuales:
    - Si la fecha está en una fila separada, la guarda como current_date.
    - Si results_only=True, salta partidos sin marcador.
    """

    rows = page.evaluate(
        """
        () => {
            const trs = Array.from(document.querySelectorAll('tr'));
            return trs.map((tr, idx) => {
                const links = Array.from(tr.querySelectorAll('a[href]')).map(a => ({
                    text: a.innerText.trim(),
                    href: a.href
                }));

                const cells = Array.from(tr.querySelectorAll('th, td')).map(td => {
                    return td.innerText.replace(/\\s+/g, ' ').trim();
                });

                return {
                    index: idx,
                    text: tr.innerText.replace(/\\s+/g, ' ').trim(),
                    cells: cells,
                    links: links
                };
            });
        }
        """
    )

    matches = []
    current_round = None
    current_date = None

    results_only = config.get("results_only", True)

    for row in rows:
        text = row.get("text", "").strip()
        cells = row.get("cells", [])
        links = row.get("links", [])

        if not text:
            continue

        # Primero intentamos detectar fecha en la fila completa
        parsed_date = parse_date_ddmmyyyy(text)

        # Si no apareció en texto completo, intentamos celda por celda
        if not parsed_date:
            for cell_text in cells:
                parsed_date = parse_date_ddmmyyyy(cell_text)
                if parsed_date:
                    break

        # Si esta fila parece ser encabezado/separador de fecha, guardamos current_date
        if parsed_date:
            current_date = parsed_date

        match_link = None
        for link in links:
            link_text = link.get("text", "")
            href = link.get("href", "")

            # Partido: France - Croatia
            # URL: /football/world/world-cup-2018/france-croatia/2kQPzUIB/
            if " - " in link_text and f"/{config['sport']}/" in href:
                match_link = link
                break

        if match_link:
            match_text = match_link["text"]
            match_url = match_link["href"]

            if " - " not in match_text:
                continue

            home_team, away_team = [x.strip() for x in match_text.split(" - ", 1)]

            date_str = parsed_date or current_date

            home_score, away_score, score_note = parse_score_from_text(text)

            # En torneos en vivo/parciales, evita fixtures futuros sin marcador.
            # También evita filas con horario tipo 03:00 que antes podían confundirse con marcador.
            if results_only and (home_score is None or away_score is None):
                continue

            # Protección adicional: si no hay fecha y el row parece fixture futuro,
            # no lo tomamos como resultado.
            if results_only and date_str is None:
                if re.search(r"\b\d{1,2}:\d{2}\b", text):
                    continue

            if not date_in_range(date_str, config["start_date"], config["end_date"]):
                continue

            matches.append({
                "fecha": date_str,
                "torneo": config["tournament_slug"],
                "stage": stage_name,
                "fase": current_round,
                "equipo_local": home_team,
                "equipo_visitante": away_team,
                "marcador_local": home_score,
                "marcador_visitante": away_score,
                "score_note": score_note,
                "is_finished": home_score is not None and away_score is not None,
                "match_url": match_url,
                "results_row_text": text,
            })

        else:
            # Si es una fila de fecha, no la confundimos con ronda/fase
            if parsed_date:
                continue

            # Normalmente las filas de ronda dicen:
            # Final 1 X 2
            # Semi-finals 1 X 2
            # Group A 1 X 2
            clean_round = text
            clean_round = re.sub(r"\b1\s+X\s+2\b", "", clean_round).strip()
            clean_round = re.sub(r"\s+", " ", clean_round)

            ignored = [
                "sort by",
                "date",
                "round",
                "show:",
                "bookmakers",
                "odds comparison",
            ]

            if clean_round and not any(x in clean_round.lower() for x in ignored):
                if len(clean_round) <= 60:
                    current_round = clean_round

    return matches


# ==========================================================
# EXTRACCIÓN DE MARCADOR POR TIEMPOS
# ==========================================================

def extract_score_details(page):
    """
    Extrae desglose por tiempos desde la página del partido.
    Ejemplo visible:
    France 4:2
    (2:1, 2:1)
    Croatia
    """

    body_text = page.locator("body").inner_text(timeout=10000)
    periods = parse_period_scores(body_text)

    home_1h = away_1h = None
    home_2h = away_2h = None
    home_extra = away_extra = None

    if len(periods) >= 1:
        home_1h, away_1h = periods[0]

    if len(periods) >= 2:
        home_2h, away_2h = periods[1]

    if len(periods) >= 3:
        home_extra, away_extra = periods[2]

    home_90 = None
    away_90 = None

    if home_1h is not None and home_2h is not None:
        home_90 = home_1h + home_2h
        away_90 = away_1h + away_2h

    return {
        "goles_local_primer_tiempo": home_1h,
        "goles_visitante_primer_tiempo": away_1h,
        "goles_local_segundo_tiempo": home_2h,
        "goles_visitante_segundo_tiempo": away_2h,
        "goles_local_extra_time": home_extra,
        "goles_visitante_extra_time": away_extra,
        "goles_local_90": home_90,
        "goles_visitante_90": away_90,
    }


# ==========================================================
# EXTRACCIÓN DE CUOTAS
# ==========================================================

def get_market_rows_with_cells(page, market):
    """
    Extrae filas solamente de la tabla correcta del mercado.
    
    market:
      - 1x2
      - ou25
      - btts
    """

    return page.evaluate(
        """
        (market) => {
            const norm = (s) => (s || '')
                .replace(/\\s+/g, ' ')
                .trim()
                .toLowerCase();

            const token = (s) => norm(s).replace(/[^a-z0-9.]/g, '');

            const isVisible = (el) => {
                const style = window.getComputedStyle(el);
                const rects = el.getClientRects();
                return style
                    && style.display !== 'none'
                    && style.visibility !== 'hidden'
                    && rects.length > 0;
            };

            const tableInfos = Array.from(document.querySelectorAll('table'))
                .filter(isVisible)
                .map((table) => {
                    const rows = Array.from(table.querySelectorAll('tr')).filter(isVisible);

                    const headerCells = rows
                        .slice(0, 6)
                        .flatMap(row => Array.from(row.querySelectorAll('th, td')).map(td => norm(td.innerText)));

                    const headerTokens = headerCells.map(token).filter(Boolean);
                    const allText = norm(table.innerText);

                    const hasBookmakers =
                        allText.includes('1xbet') ||
                        allText.includes('888sport') ||
                        allText.includes('bet365') ||
                        allText.includes('betfair') ||
                        allText.includes('betsafe') ||
                        allText.includes('betsson') ||
                        allText.includes('betway') ||
                        allText.includes('bwin') ||
                        allText.includes('comeon') ||
                        allText.includes('unibet') ||
                        allText.includes('william hill') ||
                        allText.includes('sbobet');

                    return {
                        table,
                        rows,
                        headerCells,
                        headerTokens,
                        allText,
                        hasBookmakers
                    };
                })
                .filter(t => t.hasBookmakers);

            const hasToken = (info, t) => info.headerTokens.includes(t);

            let chosen = null;

            if (market === '1x2') {
                chosen = tableInfos.find(info =>
                    hasToken(info, '1') &&
                    hasToken(info, 'x') &&
                    hasToken(info, '2') &&
                    !hasToken(info, 'over') &&
                    !hasToken(info, 'under') &&
                    !hasToken(info, 'yes') &&
                    !hasToken(info, 'no')
                );
            }

            if (market === 'ou25') {
                chosen = tableInfos.find(info =>
                    hasToken(info, 'total') &&
                    hasToken(info, 'over') &&
                    hasToken(info, 'under')
                );
            }

            if (market === 'btts') {
                chosen = tableInfos.find(info =>
                    hasToken(info, 'yes') &&
                    hasToken(info, 'no') &&
                    !hasToken(info, 'over') &&
                    !hasToken(info, 'under')
                );
            }

            if (!chosen) {
                return [];
            }

            return chosen.rows.map((tr) => {
                const cells = Array.from(tr.querySelectorAll('th, td')).filter(isVisible).map((td) => {
                    const directOdd = td.getAttribute('data-odd') || td.dataset.odd || '';

                    const childOddEl = td.querySelector('[data-odd]');
                    const childOdd = childOddEl
                        ? (childOddEl.getAttribute('data-odd') || childOddEl.dataset.odd || '')
                        : '';

                    const links = Array.from(td.querySelectorAll('a'))
                        .map(a => a.innerText.trim())
                        .filter(Boolean);

                    const imgs = Array.from(td.querySelectorAll('img')).map(img => {
                        return img.alt || img.title || img.getAttribute('aria-label') || '';
                    }).filter(Boolean);

                    return {
                        text: td.innerText.replace(/\\s+/g, ' ').trim(),
                        data_odd: directOdd || childOdd,
                        link_text: links.join(' '),
                        img_alt: imgs.join(' '),
                    };
                });

                return {
                    text: tr.innerText.replace(/\\s+/g, ' ').trim(),
                    cells: cells
                };
            });
        }
        """,
        market,
    )


def activate_market(page, market_hash):
    """
    Activa mercado por hash y también intenta dar click en el link/tab real.
    Ejemplos:
      1x2 -> #1x2
      ou  -> #ou
      bts -> #bts
    """

    try:
        page.evaluate(
            """
            (marketHash) => {
                const wanted = '#' + marketHash;

                const isVisible = (el) => {
                    const style = window.getComputedStyle(el);
                    return style
                        && style.display !== 'none'
                        && style.visibility !== 'hidden'
                        && el.offsetParent !== null;
                };

                const links = Array.from(document.querySelectorAll('a[href]'));

                const target = links.find(a => {
                    const href = a.getAttribute('href') || '';
                    return href.endsWith(wanted) || href.includes(wanted);
                });

                if (target && isVisible(target)) {
                    target.click();
                } else {
                    window.location.hash = marketHash;
                    window.dispatchEvent(new HashChangeEvent('hashchange'));
                }
            }
            """,
            market_hash,
        )

        time.sleep(1.5)

    except Exception:
        pass


def page_has_words(page, words):
    """
    Verifica que la página activa tenga encabezados esperados.
    Sirve para no extraer 1X2 cuando creíamos estar en OU.
    """
    try:
        body = page.locator("body").inner_text(timeout=5000).lower()
        return all(w.lower() in body for w in words)
    except Exception:
        return False


def click_over_under_25_if_possible(page):
    """
    En OU intenta seleccionar la línea 2.5.
    """

    try:
        page.evaluate(
            """
            () => {
                const isVisible = (el) => {
                    const style = window.getComputedStyle(el);
                    return style
                        && style.display !== 'none'
                        && style.visibility !== 'hidden'
                        && el.offsetParent !== null;
                };

                const candidates = Array.from(document.querySelectorAll('a, button, li, span, div'));

                const target = candidates.find(el => {
                    const txt = (el.innerText || '').trim();
                    return txt === '2.5' && isVisible(el);
                });

                if (target) {
                    target.click();
                }
            }
            """
        )

        time.sleep(1.5)
        return True

    except Exception:
        return False


def row_matches_bookmaker(row, bookmaker):
    target = normalize_bookmaker(bookmaker)

    row_text = normalize_bookmaker(row.get("text", ""))

    if target and target in row_text:
        return True

    for cell in row.get("cells", []):
        combined = " ".join([
            cell.get("text", ""),
            cell.get("link_text", ""),
            cell.get("img_alt", ""),
        ])
        if target in normalize_bookmaker(combined):
            return True

    return False


def extract_odds_numbers_from_row(row):
    """
    Preferimos data-odd cuando existe.
    Si no, usamos texto visible.
    """
    values = []

    for cell in row.get("cells", []):
        data_odd = cell.get("data_odd")
        val = to_float(data_odd)

        if val is not None:
            values.append(val)
            continue

        # Si no hay data-odd, usamos decimales visibles en la celda
        nums = extract_decimal_numbers(cell.get("text", ""))
        values.extend(nums)

    # Limpiamos valores imposibles, pero dejamos 2.5 porque puede aparecer como línea OU.
    clean = []
    for v in values:
        if 1.01 <= v <= 100 or abs(v - 2.5) < 0.0001:
            clean.append(v)

    return clean


def extract_market_odds(page, bookmakers, market):
    """
    market:
      - 1x2
      - ou25
      - btts

    Regresa:
      odds_long: una fila por bookmaker/selección.
      odds_wide: dict agregado para columnas principales.
    """

    rows = get_market_rows_with_cells(page, market)
    if not rows:
        return []

    odds_long = []

    for bookmaker in bookmakers:
        matched_row = None

        for row in rows:
            if row_matches_bookmaker(row, bookmaker):
                matched_row = row
                break

        if not matched_row:
            continue

        nums = extract_odds_numbers_from_row(matched_row)

        if market == "1x2":
            # Esperamos 3 cuotas: local, empate, visitante
            if len(nums) >= 3:
                home, draw, away = nums[-3], nums[-2], nums[-1]

                odds_long.extend([
                    {
                        "bookmaker": bookmaker,
                        "market": "1x2",
                        "selection": "home",
                        "line": None,
                        "odds": home,
                    },
                    {
                        "bookmaker": bookmaker,
                        "market": "1x2",
                        "selection": "draw",
                        "line": None,
                        "odds": draw,
                    },
                    {
                        "bookmaker": bookmaker,
                        "market": "1x2",
                        "selection": "away",
                        "line": None,
                        "odds": away,
                    },
                ])

        elif market == "ou25":
            # Puede venir como: 2.5, over, under
            # Tomamos las últimas 2 como over/under
            if len(nums) >= 2:
                over, under = nums[-2], nums[-1]

                odds_long.extend([
                    {
                        "bookmaker": bookmaker,
                        "market": "over_under",
                        "selection": "over",
                        "line": 2.5,
                        "odds": over,
                    },
                    {
                        "bookmaker": bookmaker,
                        "market": "over_under",
                        "selection": "under",
                        "line": 2.5,
                        "odds": under,
                    },
                ])

        elif market == "btts":
            # Esperamos 2 cuotas: yes/no
            if len(nums) >= 2:
                yes, no = nums[-2], nums[-1]

                odds_long.extend([
                    {
                        "bookmaker": bookmaker,
                        "market": "btts",
                        "selection": "yes",
                        "line": None,
                        "odds": yes,
                    },
                    {
                        "bookmaker": bookmaker,
                        "market": "btts",
                        "selection": "no",
                        "line": None,
                        "odds": no,
                    },
                ])

    return odds_long


def aggregate_odds(odds_long, reference_bookmaker=None):
    """
    Crea columnas agregadas:
    - cuota_*: promedio de las casas seleccionadas, para mantener compatibilidad
    - avg_cuota_*: promedio explícito de casas seleccionadas
    - best_cuota_*: mejor cuota entre casas seleccionadas
    - ref_cuota_*: cuota del book de referencia
    """

    df = pd.DataFrame(odds_long)

    output = {
        # Promedio, nombres anteriores
        "cuota_local": None,
        "cuota_empate": None,
        "cuota_visitante": None,
        "cuota_over_25_goles": None,
        "cuota_under_25_goles": None,
        "cuota_btts_yes": None,
        "cuota_btts_no": None,

        # Promedio explícito
        "avg_cuota_local": None,
        "avg_cuota_empate": None,
        "avg_cuota_visitante": None,
        "avg_cuota_over_25_goles": None,
        "avg_cuota_under_25_goles": None,
        "avg_cuota_btts_yes": None,
        "avg_cuota_btts_no": None,

        # Mejor cuota
        "best_cuota_local": None,
        "best_cuota_empate": None,
        "best_cuota_visitante": None,
        "best_cuota_over_25_goles": None,
        "best_cuota_under_25_goles": None,
        "best_cuota_btts_yes": None,
        "best_cuota_btts_no": None,

        # Book de referencia
        "reference_bookmaker": reference_bookmaker,
        "ref_cuota_local": None,
        "ref_cuota_empate": None,
        "ref_cuota_visitante": None,
        "ref_cuota_over_25_goles": None,
        "ref_cuota_under_25_goles": None,
        "ref_cuota_btts_yes": None,
        "ref_cuota_btts_no": None,
    }

    if df.empty:
        return output

    mapping = {
        ("1x2", "home", None): (
            "cuota_local",
            "avg_cuota_local",
            "best_cuota_local",
            "ref_cuota_local",
        ),
        ("1x2", "draw", None): (
            "cuota_empate",
            "avg_cuota_empate",
            "best_cuota_empate",
            "ref_cuota_empate",
        ),
        ("1x2", "away", None): (
            "cuota_visitante",
            "avg_cuota_visitante",
            "best_cuota_visitante",
            "ref_cuota_visitante",
        ),
        ("over_under", "over", 2.5): (
            "cuota_over_25_goles",
            "avg_cuota_over_25_goles",
            "best_cuota_over_25_goles",
            "ref_cuota_over_25_goles",
        ),
        ("over_under", "under", 2.5): (
            "cuota_under_25_goles",
            "avg_cuota_under_25_goles",
            "best_cuota_under_25_goles",
            "ref_cuota_under_25_goles",
        ),
        ("btts", "yes", None): (
            "cuota_btts_yes",
            "avg_cuota_btts_yes",
            "best_cuota_btts_yes",
            "ref_cuota_btts_yes",
        ),
        ("btts", "no", None): (
            "cuota_btts_no",
            "avg_cuota_btts_no",
            "best_cuota_btts_no",
            "ref_cuota_btts_no",
        ),
    }

    ref_norm = normalize_bookmaker(reference_bookmaker) if reference_bookmaker else None

    for (market, selection, line), (old_avg_col, avg_col, best_col, ref_col) in mapping.items():
        if line is None:
            mask = (df["market"] == market) & (df["selection"] == selection)
        else:
            mask = (
                (df["market"] == market)
                & (df["selection"] == selection)
                & (df["line"] == line)
            )

        vals = df.loc[mask, "odds"].dropna().tolist()

        if vals:
            avg_value = round(float(pd.Series(vals).mean()), 4)
            best_value = round(float(pd.Series(vals).max()), 4)

            # Mantiene las columnas anteriores como promedio
            output[old_avg_col] = avg_value

            # Nuevas columnas explícitas de promedio
            output[avg_col] = avg_value
            output[best_col] = best_value

        # Cuota del book de referencia
        if ref_norm:
            ref_df = df.loc[mask].copy()

            if not ref_df.empty:
                ref_df["bookmaker_norm"] = ref_df["bookmaker"].apply(normalize_bookmaker)

                ref_vals = ref_df.loc[
                    ref_df["bookmaker_norm"] == ref_norm,
                    "odds"
                ].dropna().tolist()

                if ref_vals:
                    output[ref_col] = round(float(ref_vals[0]), 4)

    return output


def scrape_match_odds(browser_context, match, config):
    match_url = match["match_url"].rstrip("/") + "/"
    bookmakers = config["bookmakers"]

    all_odds_long = []

    page = browser_context.new_page()

    try:
        # Página base para marcador por tiempos
        page.goto(match_url, wait_until="domcontentloaded", timeout=45000)
        soft_wait_networkidle(page)
        sleep_random(config)

        score_details = extract_score_details(page)

        if config["debug"]:
            save_debug(
                page,
                f"match_base_{match['equipo_local']}_{match['equipo_visitante']}",
                config,
            )

        # 1X2
        if config["markets"].get("1x2"):
            load_market_page(page, match_url, "1x2", config)
            sleep_random(config)

            odds = extract_market_odds(page, bookmakers, "1x2")
            all_odds_long.extend(odds)

            if config["debug"] and not odds:
                save_debug(
                    page,
                    f"no_odds_1x2_{match['equipo_local']}_{match['equipo_visitante']}",
                    config,
                )

        # Over/Under 2.5
        if config["markets"].get("over_under_25"):
            load_market_page(page, match_url, "ou", config)
            click_over_under_25_if_possible(page)
            sleep_random(config)

            odds = extract_market_odds(page, bookmakers, "ou25")

            if not odds:
                print(
                    f"AVISO: No se extrajo OU 2.5 en "
                    f"{match['equipo_local']} vs {match['equipo_visitante']}"
                )

            all_odds_long.extend(odds)

            if config["debug"] and not odds:
                save_debug(
                    page,
                    f"no_odds_ou25_{match['equipo_local']}_{match['equipo_visitante']}",
                    config,
                )

        # BTTS
        if config["markets"].get("btts"):
            load_market_page(page, match_url, "bts", config)
            sleep_random(config)

            odds = extract_market_odds(page, bookmakers, "btts")

            if not odds:
                print(
                    f"AVISO: No se extrajo BTTS en "
                    f"{match['equipo_local']} vs {match['equipo_visitante']}"
                )

            all_odds_long.extend(odds)

            if config["debug"] and not odds:
                save_debug(
                    page,
                    f"no_odds_btts_{match['equipo_local']}_{match['equipo_visitante']}",
                    config,
                )

        odds_agg = aggregate_odds(
            all_odds_long,
            reference_bookmaker=config.get("reference_bookmaker"),
        )        

        main_row = {
            **match,
            **score_details,
            **odds_agg,
            "bookmakers_considered": ", ".join(bookmakers),
            "scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        for row in all_odds_long:
            row["fecha"] = match["fecha"]
            row["torneo"] = match["torneo"]
            row["stage"] = match["stage"]
            row["fase"] = match["fase"]
            row["equipo_local"] = match["equipo_local"]
            row["equipo_visitante"] = match["equipo_visitante"]
            row["match_url"] = match["match_url"]

        return main_row, all_odds_long

    except Exception as e:
        print(f"ERROR partido {match['equipo_local']} vs {match['equipo_visitante']}: {e}")

        if config["debug"]:
            save_debug(
                page,
                f"error_{match['equipo_local']}_{match['equipo_visitante']}",
                config,
            )

        main_row = {
            **match,
            "error": str(e),
            "scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        return main_row, all_odds_long

    finally:
        page.close()


# ==========================================================
# MAIN
# ==========================================================

def build_validation_report(df_main, df_odds_long):
    """
    Crea reportes de validación:
    1) resumen general
    2) validación por partido
    3) conteo de casas por partido/mercado
    """

    validation_rows = []

    total_matches = len(df_main)

    checks = {
        "partidos_total": total_matches,
        "sin_fecha": df_main["fecha"].isna().sum() if "fecha" in df_main.columns else total_matches,
        "sin_equipo_local": df_main["equipo_local"].isna().sum() if "equipo_local" in df_main.columns else total_matches,
        "sin_equipo_visitante": df_main["equipo_visitante"].isna().sum() if "equipo_visitante" in df_main.columns else total_matches,
        "sin_marcador_local": df_main["marcador_local"].isna().sum() if "marcador_local" in df_main.columns else total_matches,
        "sin_marcador_visitante": df_main["marcador_visitante"].isna().sum() if "marcador_visitante" in df_main.columns else total_matches,

        "sin_cuota_local": df_main["cuota_local"].isna().sum() if "cuota_local" in df_main.columns else total_matches,
        "sin_cuota_empate": df_main["cuota_empate"].isna().sum() if "cuota_empate" in df_main.columns else total_matches,
        "sin_cuota_visitante": df_main["cuota_visitante"].isna().sum() if "cuota_visitante" in df_main.columns else total_matches,

        "sin_over_25": df_main["cuota_over_25_goles"].isna().sum() if "cuota_over_25_goles" in df_main.columns else total_matches,
        "sin_under_25": df_main["cuota_under_25_goles"].isna().sum() if "cuota_under_25_goles" in df_main.columns else total_matches,

        "sin_btts_yes": df_main["cuota_btts_yes"].isna().sum() if "cuota_btts_yes" in df_main.columns else total_matches,
        "sin_btts_no": df_main["cuota_btts_no"].isna().sum() if "cuota_btts_no" in df_main.columns else total_matches,
    }

    for check_name, value in checks.items():
        validation_rows.append({
            "check": check_name,
            "value": value,
            "status": "OK" if value == 0 or check_name == "partidos_total" else "REVISAR",
        })

    df_validation_summary = pd.DataFrame(validation_rows)

    # Validación partido por partido
    df_match_validation = df_main.copy()

    required_cols = [
        "cuota_local",
        "cuota_empate",
        "cuota_visitante",
        "cuota_over_25_goles",
        "cuota_under_25_goles",
        "cuota_btts_yes",
        "cuota_btts_no",
    ]

    for col in required_cols:
        if col not in df_match_validation.columns:
            df_match_validation[col] = None

    df_match_validation["has_1x2"] = (
        df_match_validation["cuota_local"].notna()
        & df_match_validation["cuota_empate"].notna()
        & df_match_validation["cuota_visitante"].notna()
    )

    df_match_validation["has_ou25"] = (
        df_match_validation["cuota_over_25_goles"].notna()
        & df_match_validation["cuota_under_25_goles"].notna()
    )

    df_match_validation["has_btts"] = (
        df_match_validation["cuota_btts_yes"].notna()
        & df_match_validation["cuota_btts_no"].notna()
    )

    keep_cols = [
        "fecha",
        "stage",
        "fase",
        "equipo_local",
        "equipo_visitante",
        "marcador_local",
        "marcador_visitante",
        "score_note",
        "has_1x2",
        "has_ou25",
        "has_btts",
        "cuota_local",
        "cuota_empate",
        "cuota_visitante",
        "cuota_over_25_goles",
        "cuota_under_25_goles",
        "cuota_btts_yes",
        "cuota_btts_no",
        "match_url",
    ]

    keep_cols = [c for c in keep_cols if c in df_match_validation.columns]
    df_match_validation = df_match_validation[keep_cols]

    # Conteo de casas por partido/mercado
    if df_odds_long.empty:
        df_market_counts = pd.DataFrame()
    else:
        group_cols = [
            "fecha",
            "equipo_local",
            "equipo_visitante",
            "market",
            "selection",
        ]

        df_market_counts = (
            df_odds_long
            .groupby(group_cols, dropna=False)
            .agg(
                bookmakers_count=("bookmaker", "nunique"),
                odds_count=("odds", "count"),
                avg_odds=("odds", "mean"),
                best_odds=("odds", "max"),
            )
            .reset_index()
        )

    return df_validation_summary, df_match_validation, df_market_counts

def is_main_row_complete(main_row, config):
    """
    Revisa si un partido quedó completo según los mercados activados.
    Si falta algo importante, permite reintentar el partido.
    """

    if main_row.get("error"):
        return False

    required_cols = []

    if config["markets"].get("1x2"):
        required_cols.extend([
            "cuota_local",
            "cuota_empate",
            "cuota_visitante",
        ])

    if config["markets"].get("over_under_25"):
        required_cols.extend([
            "cuota_over_25_goles",
            "cuota_under_25_goles",
        ])

    if config["markets"].get("btts"):
        required_cols.extend([
            "cuota_btts_yes",
            "cuota_btts_no",
        ])

    for col in required_cols:
        value = main_row.get(col)

        if value is None:
            return False

    return True

def load_config_from_file(config_path):
    """
    Carga un archivo de configuración externo.
    Ejemplo:
      python betexplorer_scraper.py --config configs/world_cup_2022.py
    """

    config_path = Path(config_path)

    if not config_path.exists():
        raise FileNotFoundError(f"No existe el archivo de config: {config_path}")

    spec = importlib.util.spec_from_file_location("custom_config", config_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    if not hasattr(module, "CONFIG"):
        raise ValueError(f"El archivo {config_path} no tiene una variable CONFIG")

    return module.CONFIG

def run_scraper(config=CONFIG):
    results_urls = build_results_urls(config)

    all_matches = []
    main_rows = []
    odds_long_rows = []

    Path(config["debug_dir"]).mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=config["headless"],
            slow_mo=150,
        )

        context = browser.new_context(
            viewport={"width": 1366, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="en-US",
        )

        page = context.new_page()

        # 1) Extraer links de partidos
        for item in results_urls:
            stage_name = item["stage_name"]
            url = item["url"]

            print(f"\nAbriendo resultados: {stage_name} | {url}")

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                soft_wait_networkidle(page)
                sleep_random(config)

                save_debug(page, f"results_{stage_name}", config)

                matches = extract_matches_from_results_page(page, stage_name, config)
                print(f"Partidos encontrados en {stage_name}: {len(matches)}")

                all_matches.extend(matches)

            except PlaywrightTimeoutError:
                print(f"Timeout en results: {url}")
                save_debug(page, f"timeout_results_{stage_name}", config)

        page.close()

        # Quitar duplicados por match_url
        unique = {}
        for m in all_matches:
            unique[m["match_url"]] = m

        all_matches = list(unique.values())

        print(f"\nTotal partidos únicos: {len(all_matches)}")

        # 2) Entrar a cada partido y sacar cuotas
        for i, match in enumerate(all_matches, start=1):
            print(
                f"[{i}/{len(all_matches)}] "
                f"{match['fecha']} | {match['equipo_local']} vs {match['equipo_visitante']}"
            )

            max_retries = config.get("max_match_retries", 1)
            retry_delay = config.get("retry_delay", 5)

            final_main_row = None
            final_odds_long = []

            for attempt in range(1, max_retries + 1):
                if attempt > 1:
                    print(
                        f"  Reintento {attempt}/{max_retries}: "
                        f"{match['equipo_local']} vs {match['equipo_visitante']}"
                    )
                    time.sleep(retry_delay)

                main_row, odds_long = scrape_match_odds(context, match, config)

                final_main_row = main_row
                final_odds_long = odds_long

                if is_main_row_complete(main_row, config):
                    break

                print(
                    f"  Partido incompleto en intento {attempt}: "
                    f"{match['equipo_local']} vs {match['equipo_visitante']}"
                )

            main_rows.append(final_main_row)
            odds_long_rows.extend(final_odds_long)

        browser.close()

    # 3) Exportar
    df_main = pd.DataFrame(main_rows)
    df_odds_long = pd.DataFrame(odds_long_rows)

    desired_order = [
        "fecha",
        "torneo",
        "stage",
        "fase",
        "equipo_local",
        "equipo_visitante",

        "goles_local_primer_tiempo",
        "goles_visitante_primer_tiempo",
        "goles_local_segundo_tiempo",
        "goles_visitante_segundo_tiempo",
        "goles_local_extra_time",
        "goles_visitante_extra_time",
        "goles_local_90",
        "goles_visitante_90",

        "marcador_local",
        "marcador_visitante",
        "score_note",
        "is_finished"

        "cuota_local",
        "cuota_empate",
        "cuota_visitante",
        "cuota_over_25_goles",
        "cuota_under_25_goles",
        "cuota_btts_yes",
        "cuota_btts_no",

        "avg_cuota_local",
        "avg_cuota_empate",
        "avg_cuota_visitante",
        "avg_cuota_over_25_goles",
        "avg_cuota_under_25_goles",
        "avg_cuota_btts_yes",
        "avg_cuota_btts_no",

        "best_cuota_local",
        "best_cuota_empate",
        "best_cuota_visitante",
        "best_cuota_over_25_goles",
        "best_cuota_under_25_goles",
        "best_cuota_btts_yes",
        "best_cuota_btts_no",

        "reference_bookmaker",
        "ref_cuota_local",
        "ref_cuota_empate",
        "ref_cuota_visitante",
        "ref_cuota_over_25_goles",
        "ref_cuota_under_25_goles",
        "ref_cuota_btts_yes",
        "ref_cuota_btts_no",

        "bookmakers_considered",
        "match_url",
        "results_row_text",
        "scraped_at",
        "error",
    ]

    existing_cols = [c for c in desired_order if c in df_main.columns]
    remaining_cols = [c for c in df_main.columns if c not in existing_cols]
    df_main = df_main[existing_cols + remaining_cols]

    output_file = Path(config["output_file"])
    output_file.parent.mkdir(parents=True, exist_ok=True)

    if config["output_format"].lower() == "xlsx":
        df_validation_summary, df_match_validation, df_market_counts = build_validation_report(
        df_main,
        df_odds_long,
    )

        with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
            df_main.to_excel(writer, sheet_name="matches", index=False)
            df_odds_long.to_excel(writer, sheet_name="odds_long", index=False)
            df_validation_summary.to_excel(writer, sheet_name="validation_summary", index=False)
            df_match_validation.to_excel(writer, sheet_name="match_validation", index=False)
            df_market_counts.to_excel(writer, sheet_name="market_counts", index=False)

        print(f"\nArchivo Excel creado: {output_file.resolve()}")

    elif config["output_format"].lower() == "csv":
        main_csv = output_file.with_suffix(".csv")
        odds_csv = output_file.with_name(output_file.stem + "_odds_long.csv")

        df_main.to_csv(main_csv, index=False, encoding="utf-8-sig")
        df_odds_long.to_csv(odds_csv, index=False, encoding="utf-8-sig")

        print(f"\nCSV principal creado: {main_csv.resolve()}")
        print(f"CSV odds_long creado: {odds_csv.resolve()}")

    else:
        raise ValueError("output_format debe ser 'xlsx' o 'csv'.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--config",
        default=None,
        help="Ruta al archivo de configuración. Ejemplo: configs/world_cup_2022.py",
    )

    args = parser.parse_args()

    if args.config:
        selected_config = load_config_from_file(args.config)
    else:
        selected_config = CONFIG

    run_scraper(selected_config)