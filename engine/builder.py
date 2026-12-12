"""OntoCalc & Check 정적 사이트 빌더 (Python 표준 라이브러리 전용, 외부 스크립트·CSS CDN 0건).

data/config.json, data/rules.json, data/products.json 을 읽어
노써치·토스·와이어커터 수준의 한국어 가전 비교·유지비 미디어 정적 웹사이트를 dist/ 에 생성한다.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import html
from itertools import combinations
import json
from pathlib import Path
import re
import shutil
from typing import Any
from urllib.parse import urlparse

try:
    from engine.calculator import (
        KST,
        calculate_jeonse_to_wolse,
        compare_products,
        is_price_fresh,
        parse_iso_datetime,
    )
except ImportError:  # 직접 스크립트 실행 시 지원
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from engine.calculator import (
        KST,
        calculate_jeonse_to_wolse,
        compare_products,
        is_price_fresh,
        parse_iso_datetime,
    )

ROOT_DIR = Path(__file__).resolve().parent.parent


def esc(text: Any) -> str:
    """HTML 이스케이프 헬퍼."""
    return html.escape(str(text), quote=True)


def fmt_krw(amount: int | None) -> str:
    """원화 포맷."""
    if amount is None:
        return "가격 숨김(만료)"
    return f"{int(amount):,}원"


def fmt_manwon(amount: int | None) -> str:
    """만원 단위 요약 포맷 (예: 25.3만원 / 8,400원)."""
    if amount is None:
        return "확인 필요"
    val = abs(int(amount))
    if val >= 10000:
        man = val / 10000.0
        if man >= 100:
            return f"{man:,.0f}만원"
        return f"{man:,.1f}만원"
    return f"{val:,}원"


def extract_short_model(prod: dict[str, Any]) -> str:
    """제품명에서 대표 모델명을 간결하게 추출."""
    name = str(prod.get("name", ""))
    m = re.search(r"\(대표:\s*([^)]+)\)", name)
    if m:
        return m.group(1).strip()
    return name


def extract_base_title(prod: dict[str, Any]) -> str:
    """제품명에서 괄호 앞 핵심 카테고리·규격명 추출."""
    name = str(prod.get("name", ""))
    return re.sub(r"\s*\(대표:[^)]+\)", "", name).strip()


def is_allowed_domain_url(url: str | None, allowed_domains: list[str]) -> bool:
    """허용 도메인(HTTPS) 여부 검증."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    for domain in allowed_domains:
        d = domain.lower().strip()
        if host == d or host.endswith("." + d):
            return True
    return False


def is_allowed_affiliate_url(url: str | None, allowed_domains: list[str]) -> bool:
    """허용된 제휴 도메인(HTTPS) 여부 검증."""
    return is_allowed_domain_url(url, allowed_domains)


def format_checked_kst(iso_str: str) -> str:
    """ISO 타임스탬프를 YYYY-MM-DD HH:MM (KST) 형식으로 변환."""
    dt = parse_iso_datetime(iso_str).astimezone(KST)
    return dt.strftime("%Y-%m-%d %H:%M (KST)")


def render_product_image(
    prod: dict[str, Any],
    config: dict[str, Any],
    frame_class: str = "prod-photo-box",
    size_px: int = 212,
) -> str:
    """허용된 이미지 도메인(coupangcdn.com) 실사 이미지 + 폴백 프레임 렌더링."""
    allowed_img = config.get("allowed_image_domains", [])
    img_url = prod.get("image_url")
    alt_text = f"{prod['name']} 대표 제품 이미지"
    short_label = extract_short_model(prod)

    if is_allowed_domain_url(img_url, allowed_img):
        return (
            f'<div class="{esc(frame_class)}">'
            f'<img src="{esc(img_url)}" alt="{esc(alt_text)}" width="{size_px}" height="{size_px}" '
            f'loading="lazy" referrerpolicy="no-referrer" '
            f'style="object-fit:contain;background:#ffffff;color:#64748b;font-size:12px;" '
            f'data-fallback-label="{esc(short_label)}">'
            f"</div>"
        )
    return (
        f'<div class="{esc(frame_class)} prod-photo-fallback">'
        f'<span>{esc(prod["type"])}<br>{esc(short_label)}</span>'
        f"</div>"
    )


def render_cum_chart_svg(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    ma: dict[str, Any],
    mb: dict[str, Any],
) -> str:
    """1~3년 누적 비용 비교 초기 SVG 차트 (SSR, JS와 동일 지오메트리)."""
    both_priced = (ma["price_krw"] is not None) and (mb["price_krw"] is not None)
    short_a = extract_short_model(prod_a)
    short_b = extract_short_model(prod_b)

    if both_priced:
        pa, pb = int(ma["price_krw"]), int(mb["price_krw"])
        ra, rb = int(ma["annual_running_krw"]), int(mb["annual_running_krw"])
        points = [
            ("초기(0년)", pa, pb),
            ("1년차", pa + ra, pb + rb),
            ("2년차", pa + ra * 2, pb + rb * 2),
            ("3년차", pa + ra * 3, pb + rb * 3),
        ]
        subtitle = "초기 기기값 + 연도별 누적 유지비 (원)"
    else:
        ra, rb = int(ma["annual_running_krw"]), int(mb["annual_running_krw"])
        points = [
            ("1년차", ra, rb),
            ("2년차", ra * 2, rb * 2),
            ("3년차", ra * 3, rb * 3),
        ]
        subtitle = "가격 만료로 1~3년 누적 유지비(전기+필터) 기준 표시"

    max_val = max(10000, max(max(a, b) for _, a, b in points))
    nice_step = max(10000, int(((max_val / 4.0) + 9999) // 10000) * 10000)
    y_max = nice_step * 4

    w, h = 600, 290
    pad_l, pad_r, pad_t, pad_b = 58, 22, 54, 42
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    def y_of(v: float) -> float:
        return pad_t + plot_h - (v / y_max) * plot_h

    grid_lines = []
    for i in range(5):
        gv = nice_step * i
        gy = y_of(gv)
        lbl = "0" if gv == 0 else f"{gv // 10000}만"
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" '
            f'stroke="#e2e8f0" stroke-dasharray="4 4" stroke-width="1"/>'
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" text-anchor="end" font-size="11" fill="#64748b">{lbl}</text>'
        )

    n = len(points)
    slot_w = plot_w / n
    bar_w = min(38.0, slot_w * 0.28)
    gap = 6.0

    bars = []
    line_a_pts = []
    line_b_pts = []
    for idx, (label, va, vb) in enumerate(points):
        cx = pad_l + slot_w * (idx + 0.5)
        xa = cx - bar_w - gap / 2.0
        xb = cx + gap / 2.0
        ya = y_of(va)
        yb = y_of(vb)
        ha = max(2.0, pad_t + plot_h - ya)
        hb = max(2.0, pad_t + plot_h - yb)

        line_a_pts.append(f"{xa + bar_w / 2:.1f},{ya:.1f}")
        line_b_pts.append(f"{xb + bar_w / 2:.1f},{yb:.1f}")

        la = fmt_manwon(va).replace("원", "")
        lb = fmt_manwon(vb).replace("원", "")
        bars.append(
            f'<rect x="{xa:.1f}" y="{ya:.1f}" width="{bar_w:.1f}" height="{ha:.1f}" rx="5" fill="#2563eb" opacity="0.9"/>'
            f'<rect x="{xb:.1f}" y="{yb:.1f}" width="{bar_w:.1f}" height="{hb:.1f}" rx="5" fill="#f97316" opacity="0.9"/>'
            f'<text x="{xa + bar_w / 2:.1f}" y="{max(pad_t - 4, ya - 6):.1f}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#1d4ed8">{esc(la)}</text>'
            f'<text x="{xb + bar_w / 2:.1f}" y="{max(pad_t - 4, yb - 6):.1f}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#c2410c">{esc(lb)}</text>'
            f'<text x="{cx:.1f}" y="{h - 14}" text-anchor="middle" font-size="12" font-weight="700" fill="#334155">{esc(label)}</text>'
        )

    trend = (
        f'<polyline points="{" ".join(line_a_pts)}" fill="none" stroke="#1d4ed8" stroke-width="2" stroke-dasharray="3 3" opacity="0.55"/>'
        f'<polyline points="{" ".join(line_b_pts)}" fill="none" stroke="#ea580c" stroke-width="2" stroke-dasharray="3 3" opacity="0.55"/>'
    )

    legend = (
        f'<circle cx="{pad_l + 6}" cy="18" r="5" fill="#2563eb"/>'
        f'<text x="{pad_l + 16}" y="22" font-size="11.5" font-weight="700" fill="#0f172a">A {esc(prod_a["type"])} ({esc(short_a)})</text>'
        f'<circle cx="{pad_l + 275}" cy="18" r="5" fill="#f97316"/>'
        f'<text x="{pad_l + 285}" y="22" font-size="11.5" font-weight="700" fill="#0f172a">B {esc(prod_b["type"])} ({esc(short_b)})</text>'
        f'<text x="{pad_l}" y="38" font-size="10.5" fill="#64748b">{esc(subtitle)}</text>'
    )

    return (
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="1년차에서 3년차 누적 비용 비교 차트" '
        f'style="width:100%;height:auto;display:block;">'
        f'{legend}{"".join(grid_lines)}{trend}{"".join(bars)}'
        f"</svg>"
    )


def render_stack_chart_svg(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    ma: dict[str, Any],
    mb: dict[str, Any],
) -> str:
    """기기값 + 3년 전기요금 + 3년 필터비 스택 바 초기 SVG 차트."""
    both_priced = (ma["price_krw"] is not None) and (mb["price_krw"] is not None)
    pa = int(ma["price_krw"]) if both_priced else 0
    pb = int(mb["price_krw"]) if both_priced else 0
    ea = int(ma["annual_electricity_krw"]) * 3
    eb = int(mb["annual_electricity_krw"]) * 3
    fa = int(prod_a["annual_filter_krw"]) * 3
    fb = int(prod_b["annual_filter_krw"]) * 3
    ta = pa + ea + fa
    tb = pb + eb + fb
    max_t = max(10000, ta, tb)

    w, h = 600, 210
    bar_x = 18
    bar_max_w = 450
    rows = [
        ("A " + prod_a["type"] + " · " + extract_short_model(prod_a), pa, ea, fa, ta, 54),
        ("B " + prod_b["type"] + " · " + extract_short_model(prod_b), pb, eb, fb, tb, 134),
    ]

    legend = (
        '<rect x="18" y="10" width="11" height="11" rx="3" fill="#1e293b"/>'
        '<text x="34" y="20" font-size="11.5" font-weight="600" fill="#334155">초기 기기값</text>'
        '<rect x="116" y="10" width="11" height="11" rx="3" fill="#2563eb"/>'
        '<text x="132" y="20" font-size="11.5" font-weight="600" fill="#334155">3년 전기요금</text>'
        '<rect x="224" y="10" width="11" height="11" rx="3" fill="#f59e0b"/>'
        '<text x="240" y="20" font-size="11.5" font-weight="600" fill="#334155">3년 필터·소모품비</text>'
    )

    parts = [legend]
    for title, p_val, e_val, f_val, tot, y_base in rows:
        wp = (p_val / max_t) * bar_max_w
        we = (e_val / max_t) * bar_max_w
        wf = (f_val / max_t) * bar_max_w
        parts.append(
            f'<text x="{bar_x}" y="{y_base - 8}" font-size="12.5" font-weight="700" fill="#0f172a">{esc(title)}</text>'
            f'<rect x="{bar_x}" y="{y_base}" width="{bar_max_w}" height="28" rx="7" fill="#f1f5f9"/>'
        )
        cur_x = float(bar_x)
        if wp > 0:
            parts.append(f'<rect x="{cur_x:.1f}" y="{y_base}" width="{max(2.0, wp):.1f}" height="28" rx="4" fill="#1e293b"/>')
            cur_x += wp
        if we > 0:
            parts.append(f'<rect x="{cur_x:.1f}" y="{y_base}" width="{max(2.0, we):.1f}" height="28" rx="4" fill="#2563eb"/>')
            cur_x += we
        if wf > 0:
            parts.append(f'<rect x="{cur_x:.1f}" y="{y_base}" width="{max(2.0, wf):.1f}" height="28" rx="4" fill="#f59e0b"/>')

        parts.append(
            f'<text x="{bar_x + bar_max_w + 10}" y="{y_base + 19}" font-size="13" font-weight="800" fill="#0f172a">{fmt_krw(tot)}</text>'
        )
        detail = (
            f"기기 {fmt_krw(p_val)} + 전기 {fmt_krw(e_val)} + 필터 {fmt_krw(f_val)}"
            if both_priced
            else f"3년 전기 {fmt_krw(e_val)} + 3년 필터 {fmt_krw(f_val)} (기기값 만료 숨김)"
        )
        parts.append(
            f'<text x="{bar_x}" y="{y_base + 45}" font-size="11" fill="#64748b">{esc(detail)}</text>'
        )

    return (
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="3년 총비용 구성 스택 바 차트" '
        f'style="width:100%;height:auto;display:block;">'
        f'{"".join(parts)}'
        f"</svg>"
    )


def generate_pair_content(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    comp: dict[str, Any],
    cat_label: str,
    cat_cfg: dict[str, Any],
) -> dict[str, Any]:
    """두 모델 조합에 특화된 결정론적 고유 분석, 페르소나 추천, 체크리스트, FAQ 생성."""
    ma = comp["metrics_a"]
    mb = comp["metrics_b"]
    short_a = extract_short_model(prod_a)
    short_b = extract_short_model(prod_b)
    months = int(cat_cfg["active_months_per_year"])

    watt_diff = abs(int(prod_a["watt_w"]) - int(prod_b["watt_w"]))
    low_watt_prod = prod_a if prod_a["watt_w"] <= prod_b["watt_w"] else prod_b
    high_watt_prod = prod_b if prod_a["watt_w"] <= prod_b["watt_w"] else prod_a

    noise_diff = abs(int(prod_a["noise_db"]) - int(prod_b["noise_db"]))
    quiet_prod = prod_a if prod_a["noise_db"] <= prod_b["noise_db"] else prod_b
    loud_prod = prod_b if prod_a["noise_db"] <= prod_b["noise_db"] else prod_a

    filter_diff = abs(int(prod_a["annual_filter_krw"]) - int(prod_b["annual_filter_krw"]))
    low_filter_prod = prod_a if prod_a["annual_filter_krw"] <= prod_b["annual_filter_krw"] else prod_b
    high_filter_prod = prod_b if prod_a["annual_filter_krw"] <= prod_b["annual_filter_krw"] else prod_a

    # 1) 심층 비교 인사이트 3종
    power_insight = (
        f"소비전력 차이는 {watt_diff}W입니다. {prod_a['type']}({short_a}, {prod_a['watt_w']}W) 대 "
        f"{prod_b['type']}({short_b}, {prod_b['watt_w']}W)를 하루 {comp['common_daily_hours']:.0f}시간씩 동일 가동하면 "
        f"월 전기요금이 {comp['monthly_electricity_diff_krw']:,}원 벌어지며, {low_watt_prod['type']} 방식이 전기세 부담이 적습니다."
    )

    if noise_diff == 0:
        noise_insight = (
            f"두 {cat_label} 모델({short_a}, {short_b})의 기준 소음은 {prod_a['noise_db']}dB로 같아 "
            f"소음보다는 소비전력과 필터 관리 구조가 체감 차이를 만듭니다."
        )
    else:
        noise_insight = (
            f"기준 소음은 {quiet_prod['type']}({extract_short_model(quiet_prod)}, {quiet_prod['noise_db']}dB)이 "
            f"{loud_prod['type']}({extract_short_model(loud_prod)}, {loud_prod['noise_db']}dB)보다 {noise_diff}dB 조용합니다. "
            f"취침 공간이나 아기방·서재처럼 정숙성이 중요하다면 {quiet_prod['type']} 쪽을 먼저 검토해 보세요."
        )

    if filter_diff == 0:
        filter_insight = (
            f"두 모델 모두 연간 소모품 비용이 {int(prod_a['annual_filter_krw']):,}원으로 동일합니다. "
            f"장기 유지비 격차는 온전히 전력 소비({prod_a['watt_w']}W vs {prod_b['watt_w']}W)에서 갈립니다."
        )
    else:
        filter_insight = (
            f"연간 필터·소모품비는 {low_filter_prod['type']}({int(low_filter_prod['annual_filter_krw']):,}원)이 "
            f"{high_filter_prod['type']}({int(high_filter_prod['annual_filter_krw']):,}원)보다 연 {filter_diff:,}원 적습니다. "
            f"3년 누적 소모품 차액만 {filter_diff * 3:,}원에 달합니다."
        )

    # 2) 페르소나 추천 불릿 (A vs B)
    def build_persona_points(me: dict[str, Any], other: dict[str, Any], my_m: dict[str, Any], other_m: dict[str, Any]) -> list[str]:
        pts: list[str] = []
        if my_m["price_krw"] is not None and other_m["price_krw"] is not None and my_m["price_krw"] < other_m["price_krw"]:
            gap = other_m["price_krw"] - my_m["price_krw"]
            pts.append(f"초기 구매 예산을 약 {gap:,}원 줄여 부담 없이 시작하고 싶은 자취·원룸 가구")
        if int(me["watt_w"]) < int(other["watt_w"]):
            pts.append(f"하루 {comp['common_daily_hours']:.0f}시간 이상 길게 켜둬도 월 전기요금({fmt_krw(my_m['monthly_electricity_krw'])}) 걱정을 덜고 싶은 분")
        else:
            pts.append(f"{me['type']} 특유의 체감 성능({me['tank_or_area']})을 우선시하며 필요한 시간만 집중 가동하는 분")
        if int(me["annual_filter_krw"]) < int(other["annual_filter_krw"]):
            pts.append(f"연간 필터 교체비({fmt_krw(me['annual_filter_krw'])})와 소모품 주문 번거로움을 줄이고 싶은 분")
        elif int(me["noise_db"]) < int(other["noise_db"]):
            pts.append(f"기준 소음 {me['noise_db']}dB 수준의 정숙한 취침·집중 환경을 중시하는 침실·서재 사용자")
        else:
            pts.append(f"{me['pros'][0]}")
        return pts[:3]

    persona_a = {
        "heading": f"이런 분은 {prod_a['type']} ({short_a})",
        "best_for": prod_a.get("best_for", prod_a["pros"][0]),
        "points": build_persona_points(prod_a, prod_b, ma, mb),
        "buy_check": prod_a.get("buy_check", prod_a["cons"][0]),
    }
    persona_b = {
        "heading": f"이런 분은 {prod_b['type']} ({short_b})",
        "best_for": prod_b.get("best_for", prod_b["pros"][0]),
        "points": build_persona_points(prod_b, prod_a, mb, ma),
        "buy_check": prod_b.get("buy_check", prod_b["cons"][0]),
    }

    # 3) 카테고리별 + 모델 맞춤 구매 전 체크리스트 3가지
    cat_key = prod_a["category"]
    if cat_key == "humidifier":
        checklist = [
            {
                "num": "01",
                "title": f"가동 시간과 누진 단계 확인 ({prod_a['watt_w']}W vs {prod_b['watt_w']}W)",
                "desc": (
                    f"겨울철 {months}개월간 하루 {comp['common_daily_hours']:.0f}시간 가동 시 두 모델의 3년 누적 전기요금은 "
                    f"{fmt_krw(ma['annual_electricity_krw'] * 3)} 대 {fmt_krw(mb['annual_electricity_krw'] * 3)}로 차이 납니다. "
                    f"우리 집 월 총 전력 사용량이 400kWh 근처라면 위 슬라이더에서 3단계(307.3원)로 바꿔 점검하세요."
                ),
            },
            {
                "num": "02",
                "title": "세척 동선 및 백화·화상 안전 점검",
                "desc": (
                    f"{short_a}({prod_a['type']})는 {prod_a.get('buy_check', prod_a['cons'][0])} "
                    f"반면 {short_b}({prod_b['type']})는 {prod_b.get('buy_check', prod_b['cons'][0])}"
                ),
            },
            {
                "num": "03",
                "title": f"수조 용량과 취침 소음 ({prod_a['noise_db']}dB vs {prod_b['noise_db']}dB)",
                "desc": (
                    f"수조·면적 기준은 {short_a}({prod_a['tank_or_area']}) 대 {short_b}({prod_b['tank_or_area']})입니다. "
                    f"밤새 물 보충 없이 쓸 수 있는 용량과 침대 옆 배치 시 소음을 함께 고려하세요."
                ),
            },
        ]
    elif cat_key == "air_purifier":
        checklist = [
            {
                "num": "01",
                "title": f"실제 설치 공간 면적 매칭 ({prod_a['tank_or_area']} vs {prod_b['tank_or_area']})",
                "desc": (
                    f"공기청정기는 방·거실 실제 면적보다 1.3~1.5배 여유 있는 적용면적을 골라야 저소음 모드로 쾌적하게 돌릴 수 있습니다. "
                    f"{short_a}는 중소형 공간, {short_b}는 넓은 거실 메인 배치에 적합합니다."
                ),
            },
            {
                "num": "02",
                "title": f"3년 필터 교체 총액 비교 ({fmt_krw(prod_a['annual_filter_krw'] * 3)} vs {fmt_krw(prod_b['annual_filter_krw'] * 3)})",
                "desc": (
                    f"공기청정기는 전기요금({fmt_krw(ma['monthly_electricity_krw'])} vs {fmt_krw(mb['monthly_electricity_krw'])})보다 "
                    f"매년 교체하는 HEPA·탈취 필터 비용이 3년 유지비의 큰 비중을 차지합니다."
                ),
            },
            {
                "num": "03",
                "title": f"365일 상시 가동 소음 ({prod_a['noise_db']}dB vs {prod_b['noise_db']}dB)",
                "desc": (
                    f"하루 16시간 이상 12개월 상시 운전하는 제품 특성상 취침 모드 소음과 센서 자동 전환 반응성을 반드시 확인하세요."
                ),
            },
        ]
    else:  # heater
        checklist = [
            {
                "num": "01",
                "title": f"누진 폭탄 및 단독 콘센트 체크 ({prod_a['watt_w']}W vs {prod_b['watt_w']}W)",
                "desc": (
                    f"전기히터는 소비전력이 커서 하루 {comp['common_daily_hours']:.0f}시간만 써도 월 {fmt_krw(ma['monthly_electricity_krw'])} 대 "
                    f"{fmt_krw(mb['monthly_electricity_krw'])} 차이가 납니다. 특히 1200W급은 멀티탭 대신 벽면 단독 콘센트 사용을 권장합니다."
                ),
            },
            {
                "num": "02",
                "title": f"근거리 복사열 vs 방 전체 온풍 순환",
                "desc": (
                    f"{short_a}({prod_a['type']})는 발밑·책상 앞을 즉각 데우는 데 유리하고, "
                    f"{short_b}({prod_b['type']})는 팬으로 방 전체 공기를 순환시키는 데 적합합니다."
                ),
            },
            {
                "num": "03",
                "title": f"전도 차단 안전장치 및 가동 소음 ({prod_a['noise_db']}dB vs {prod_b['noise_db']}dB)",
                "desc": (
                    f"실내 난방기기는 넘어짐 자동 전원 차단, 과열 방지 센서, 그리고 화상·가연물 안전거리 확보가 필수입니다."
                ),
            },
        ]

    # 4) FAQ 4종 (아코디언 + JSON-LD FAQPage 스키마)
    cheaper_3yr_name = (
        f"{prod_a['type']}({short_a})"
        if comp["cheaper_tco_id"] == prod_a["id"]
        else (
            f"{prod_b['type']}({short_b})"
            if comp["cheaper_tco_id"] == prod_b["id"]
            else (f"{prod_a['type']}({short_a})" if comp["cheaper_running_id"] == prod_a["id"] else f"{prod_b['type']}({short_b})")
        )
    )
    diff_3yr_text = (
        fmt_krw(comp["tco_3yr_diff_krw"])
        if comp["tco_3yr_diff_krw"] is not None
        else f"유지비 기준 {fmt_krw(comp['running_3yr_diff_krw'])}"
    )

    faqs = [
        {
            "q": f"{short_a}({prod_a['type']})와 {short_b}({prod_b['type']}) 중 3년 총비용이 더 적은 모델은?",
            "a": (
                f"동일 사용 조건(하루 {comp['common_daily_hours']:.0f}시간, 연 {months}개월 가동, 한전 2단계 214.6원/kWh 기준)으로 계산하면 "
                f"{cheaper_3yr_name} 쪽이 3년간 약 {diff_3yr_text} 더 유리합니다. "
                f"가정별 사용시간이나 누진 단계가 다르면 상단 슬라이더를 움직여 즉시 다시 확인할 수 있습니다."
            ),
        },
        {
            "q": f"두 모델의 한 달 전기요금 차이는 어느 정도인가요?",
            "a": (
                f"{short_a}({prod_a['watt_w']}W)는 월 {ma['monthly_kwh']:.2f}kWh로 추정 전기요금 {fmt_krw(ma['monthly_electricity_krw'])}, "
                f"{short_b}({prod_b['watt_w']}W)는 월 {mb['monthly_kwh']:.2f}kWh로 추정 전기요금 {fmt_krw(mb['monthly_electricity_krw'])}입니다. "
                f"기후환경요금·연료비조정요금·부가세 10%·전력기금 3.7%를 모두 포함한 월 격차는 {fmt_krw(comp['monthly_electricity_diff_krw'])}입니다."
            ),
        },
        {
            "q": f"필터·소모품 교체 비용까지 합치면 손익분기는 언제인가요?",
            "a": (
                f"{short_a}의 연간 소모품비는 {fmt_krw(prod_a['annual_filter_krw'])}, "
                f"{short_b}는 {fmt_krw(prod_b['annual_filter_krw'])}입니다. {comp['break_even_summary']}"
            ),
        },
        {
            "q": f"취침용·거실용으로 고를 때 {prod_a['type']}과 {prod_b['type']} 중 어떤 기준을 먼저 볼까요?",
            "a": (
                f"정숙성이 우선인 침실·서재라면 기준 소음이 낮은 {quiet_prod['type']}({extract_short_model(quiet_prod)}, {quiet_prod['noise_db']}dB)을, "
                f"유지비와 공간 사양({prod_a['tank_or_area']} vs {prod_b['tank_or_area']})이 우선이라면 "
                f"상단 '이런 분은 A / 이런 분은 B' 페르소나 추천 카드와 구매 전 체크리스트를 대조해 보시기 바랍니다."
            ),
        },
    ]

    return {
        "power_insight": power_insight,
        "noise_insight": noise_insight,
        "filter_insight": filter_insight,
        "persona_a": persona_a,
        "persona_b": persona_b,
        "checklist": checklist,
        "faqs": faqs,
    }


def build_css() -> str:
    """노써치·토스·와이어커터급 완전 오프라인 반응형 디자인 시스템 CSS (외부 CDN 0건)."""
    return """/* OntoCalc & Check — Premium Commerce Review & TCO Media UI (외부 CDN 0건) */
:root {
  --bg: #f4f6fa;
  --surface: #ffffff;
  --surface-alt: #f8fafc;
  --surface-tint: #eef4ff;
  --border: #e5e9f2;
  --border-strong: #cbd5e1;
  --text: #0f172a;
  --text-secondary: #334155;
  --muted: #64748b;

  --navy-950: #0b1221;
  --navy-900: #0f172a;
  --navy-800: #1e293b;

  --blue: #2563eb;
  --blue-dark: #1d4ed8;
  --blue-soft: #eff6ff;
  --blue-border: #bfdbfe;

  --orange: #ea580c;
  --orange-bright: #f97316;
  --orange-dark: #c2410c;
  --orange-soft: #fff7ed;
  --orange-border: #fed7aa;

  --emerald: #059669;
  --emerald-dark: #047857;
  --emerald-soft: #ecfdf5;
  --emerald-border: #a7f3d0;

  --amber: #d97706;
  --amber-soft: #fffbeb;
  --amber-border: #fde68a;

  --red: #dc2626;
  --red-soft: #fef2f2;
  --red-border: #fecaca;

  --radius-sm: 10px;
  --radius: 16px;
  --radius-lg: 22px;
  --shadow-sm: 0 2px 8px rgba(15, 23, 42, 0.05);
  --shadow: 0 6px 24px rgba(15, 23, 42, 0.06);
  --shadow-lg: 0 14px 36px rgba(15, 23, 42, 0.1);
}

*, *::before, *::after {
  box-sizing: border-box;
}

html {
  scroll-behavior: smooth;
}

html, body {
  margin: 0;
  padding: 0;
  max-width: 100%;
  overflow-x: clip;
  background: var(--bg);
  color: var(--text);
  font-family: "Pretendard Variable", "Pretendard", "SUIT", "Apple SD Gothic Neo", "Malgun Gothic", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
  word-break: keep-all;
}

.grid-2 > *, .grid-3 > *, .vs-showdown > *, .charts-grid > *,
.control-grid > *, .kpi-grid > *, .trust-strip > *, .toss-result-hero > * {
  min-width: 0;
}

body.has-sticky-bar {
  padding-bottom: 84px;
}

.num, .kpi-value, .price-big, .toss-big-num, .score-num, td {
  font-variant-numeric: tabular-nums;
}

a {
  color: var(--blue);
  text-decoration: none;
}
a:hover {
  text-decoration: underline;
}

/* 1. 최상단 슬림 공정위 고지 바 */
.ftc-notice {
  background: #0f172a;
  border-bottom: 1px solid rgba(148, 163, 184, 0.22);
  color: #cbd5e1;
  font-size: 0.79rem;
  font-weight: 500;
  padding: 7px 16px;
  text-align: center;
  letter-spacing: -0.01em;
}

/* 2. 스티키 상단 네비게이션 */
.site-header {
  background: rgba(255, 255, 255, 0.94);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  z-index: 40;
}

.header-inner {
  max-width: 1120px;
  margin: 0 auto;
  padding: 13px 20px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  font-size: 1.15rem;
  font-weight: 900;
  color: var(--navy-900);
  letter-spacing: -0.03em;
}
.brand:hover {
  text-decoration: none;
}
.brand-mark {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: linear-gradient(135deg, var(--blue) 0%, #0ea5e9 100%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  font-size: 0.85rem;
  font-weight: 900;
  box-shadow: 0 3px 10px rgba(37, 99, 235, 0.3);
}
.brand-text span {
  color: var(--blue);
}

.nav-links {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 0.9rem;
  font-weight: 600;
}
.nav-links a {
  color: var(--text-secondary);
  padding: 6px 12px;
  border-radius: 999px;
  transition: background 0.15s, color 0.15s;
}
.nav-links a:hover {
  background: var(--blue-soft);
  color: var(--blue);
  text-decoration: none;
}

/* 3. 레이아웃 컨테이너 */
.container {
  max-width: 1120px;
  margin: 0 auto;
  padding: 24px 20px 64px;
}

/* 4. 프리미엄 다크 네이비 히어로 */
.hero-dark {
  background: radial-gradient(circle at 85% 15%, rgba(37, 99, 235, 0.28), transparent 45%),
              radial-gradient(circle at 12% 88%, rgba(16, 185, 129, 0.16), transparent 42%),
              linear-gradient(135deg, #0b1221 0%, #13213c 55%, #1e293b 100%);
  color: #ffffff;
  border-radius: var(--radius-lg);
  padding: 40px 34px 34px;
  margin-bottom: 28px;
  box-shadow: var(--shadow-lg);
  position: relative;
  overflow: hidden;
}
.hero-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: rgba(59, 130, 246, 0.2);
  border: 1px solid rgba(147, 197, 253, 0.35);
  color: #bfdbfe;
  font-size: 0.8rem;
  font-weight: 700;
  padding: 5px 12px;
  border-radius: 999px;
  margin-bottom: 16px;
}
.hero-dark h1 {
  margin: 0 0 14px;
  font-size: 2.05rem;
  font-weight: 900;
  line-height: 1.28;
  letter-spacing: -0.03em;
  color: #ffffff;
  max-width: 780px;
}
.hero-dark h1 em {
  font-style: normal;
  color: #60a5fa;
}
.hero-dark .hero-sub {
  margin: 0 0 24px;
  color: #cbd5e1;
  font-size: 1.02rem;
  max-width: 680px;
  line-height: 1.65;
}
.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 28px;
}
.btn-hero-primary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: linear-gradient(135deg, #2563eb, #1d4ed8);
  color: #ffffff;
  font-weight: 800;
  font-size: 0.96rem;
  padding: 12px 22px;
  border-radius: 12px;
  box-shadow: 0 6px 20px rgba(37, 99, 235, 0.4);
  transition: transform 0.15s, box-shadow 0.15s;
}
.btn-hero-primary:hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 24px rgba(37, 99, 235, 0.5);
  text-decoration: none;
}
.btn-hero-ghost {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.22);
  color: #f8fafc;
  font-weight: 700;
  font-size: 0.94rem;
  padding: 12px 20px;
  border-radius: 12px;
}
.btn-hero-ghost:hover {
  background: rgba(255, 255, 255, 0.16);
  text-decoration: none;
}

/* 신뢰 지표 카드 3개 */
.trust-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
.trust-card {
  background: rgba(255, 255, 255, 0.07);
  border: 1px solid rgba(255, 255, 255, 0.13);
  border-radius: 14px;
  padding: 16px 18px;
}
.trust-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}
.trust-card-title {
  font-size: 0.94rem;
  font-weight: 800;
  color: #ffffff;
}
.trust-pill {
  font-size: 0.74rem;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(16, 185, 129, 0.2);
  color: #6ee7b7;
  white-space: nowrap;
}
.trust-card p {
  margin: 0;
  font-size: 0.83rem;
  color: #cbd5e1;
  line-height: 1.5;
}

/* 서브 페이지 라이트 히어로 */
.hero {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 28px 28px;
  margin-bottom: 24px;
  box-shadow: var(--shadow);
}
.hero h1 {
  margin: 8px 0 10px;
  font-size: 1.72rem;
  font-weight: 900;
  line-height: 1.3;
  letter-spacing: -0.025em;
}
.hero p {
  margin: 0;
  color: var(--muted);
}

/* 공통 배지 & 섹션 헤더 */
.breadcrumb {
  font-size: 0.84rem;
  color: var(--muted);
  font-weight: 600;
  margin-bottom: 10px;
}
.breadcrumb a {
  color: var(--muted);
}
.breadcrumb a:hover {
  color: var(--blue);
}

.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin: 34px 0 16px;
}
.section-title {
  font-size: 1.38rem;
  font-weight: 900;
  margin: 0;
  letter-spacing: -0.025em;
  color: var(--navy-900);
}
.section-sub {
  margin: 4px 0 0;
  font-size: 0.9rem;
  color: var(--muted);
}

.badge-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 0.78rem;
  font-weight: 700;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--surface-alt);
  color: var(--text-secondary);
  border: 1px solid var(--border);
}
.badge-blue {
  background: var(--blue-soft);
  color: var(--blue-dark);
  border-color: var(--blue-border);
}
.badge-orange {
  background: var(--orange-soft);
  color: var(--orange-dark);
  border-color: var(--orange-border);
}
.badge-green {
  background: var(--emerald-soft);
  color: var(--emerald-dark);
  border-color: var(--emerald-border);
}
.badge-warn {
  background: var(--amber-soft);
  color: #b45309;
  border-color: var(--amber-border);
}

/* 카테고리 필터 바 */
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 14px 0 20px;
}
.filter-btn {
  border: 1px solid var(--border-strong);
  background: var(--surface);
  color: var(--text-secondary);
  padding: 9px 16px;
  border-radius: 999px;
  font-size: 0.9rem;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.15s;
}
.filter-btn:hover {
  border-color: var(--blue);
  color: var(--blue);
}
.filter-btn.active {
  background: var(--navy-900);
  color: #ffffff;
  border-color: var(--navy-900);
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.18);
}

/* 그리드 */
.grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
}

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 22px;
  box-shadow: var(--shadow);
}
.card h2, .card h3 {
  margin-top: 0;
  letter-spacing: -0.02em;
}
.meta-line {
  font-size: 0.85rem;
  color: var(--muted);
}

/* 5. 메인 허브 VS 매치업 카드 (실사 2열 + VS 엠블럼) */
.matchup-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 20px;
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}
.matchup-card:hover {
  transform: translateY(-3px);
  box-shadow: var(--shadow-lg);
  border-color: #bfdbfe;
}

.matchup-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.diff-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: var(--emerald-soft);
  color: var(--emerald-dark);
  border: 1px solid var(--emerald-border);
  font-size: 0.8rem;
  font-weight: 800;
  padding: 4px 11px;
  border-radius: 999px;
}

.matchup-stage {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
  gap: 10px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 14px 12px;
}
.matchup-side {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 7px;
  min-width: 0;
}
.hub-photo-box {
  width: 112px;
  height: 112px;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}
.hub-photo-box img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
.matchup-side-type {
  font-size: 0.8rem;
  font-weight: 800;
  color: var(--navy-900);
}
.matchup-side-model {
  font-size: 0.76rem;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
.matchup-side-spec {
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--blue-dark);
  background: var(--blue-soft);
  padding: 2px 8px;
  border-radius: 999px;
}

.vs-emblem {
  width: 38px;
  height: 38px;
  border-radius: 999px;
  background: linear-gradient(135deg, #0f172a, #334155);
  color: #ffffff;
  font-size: 0.8rem;
  font-weight: 900;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.24);
  letter-spacing: 0.03em;
  flex-shrink: 0;
}

.matchup-title {
  margin: 0;
  font-size: 1.08rem;
  font-weight: 800;
  color: var(--navy-900);
  line-height: 1.35;
}
.matchup-verdict {
  background: var(--blue-soft);
  border-left: 3px solid var(--blue);
  border-radius: 8px;
  padding: 9px 12px;
  font-size: 0.85rem;
  font-weight: 600;
  color: #1e3a8a;
  line-height: 1.5;
}
.btn-matchup {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  background: var(--navy-900);
  color: #ffffff;
  font-weight: 800;
  font-size: 0.92rem;
  padding: 12px 16px;
  border-radius: 12px;
  transition: background 0.15s;
}
.btn-matchup:hover {
  background: var(--blue);
  text-decoration: none;
}

/* 6. 에디토리얼 인포그래픽 섹션 */
.editorial-section {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 28px 26px;
  margin: 34px 0 28px;
  box-shadow: var(--shadow);
}
.editorial-card {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.editorial-svg-wrap {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 10px;
}
.editorial-card h3 {
  margin: 0;
  font-size: 1rem;
  font-weight: 800;
  color: var(--navy-900);
}
.editorial-card p {
  margin: 0;
  font-size: 0.87rem;
  color: var(--text-secondary);
  line-height: 1.6;
}

/* 전월세 배너 스포트라이트 */
.jw-spotlight {
  background: linear-gradient(135deg, #eff6ff 0%, #f0fdf4 100%);
  border: 1px solid #bfdbfe;
  border-radius: var(--radius-lg);
  padding: 24px 26px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin-bottom: 24px;
}
.jw-spotlight h2 {
  margin: 4px 0 6px;
  font-size: 1.24rem;
  font-weight: 900;
  color: var(--navy-900);
}
.jw-spotlight p {
  margin: 0;
  color: var(--text-secondary);
  font-size: 0.92rem;
  max-width: 660px;
}

/* 7. 비교 상세 페이지 Above-the-Fold VS 쇼케이스 */
.compare-header-strip {
  background: linear-gradient(135deg, #0b1221 0%, #162544 100%);
  color: #ffffff;
  border-radius: var(--radius-lg);
  padding: 24px 26px;
  margin-bottom: 20px;
  box-shadow: var(--shadow);
}
.compare-header-strip .breadcrumb,
.compare-header-strip .breadcrumb a {
  color: #94a3b8;
}
.compare-header-strip h1 {
  margin: 4px 0 10px;
  font-size: 1.62rem;
  font-weight: 900;
  line-height: 1.3;
  letter-spacing: -0.025em;
  color: #ffffff;
}
.compare-takeaway {
  margin: 0;
  font-size: 0.96rem;
  color: #e2e8f0;
  line-height: 1.55;
}
.compare-header-strip .badge {
  background: rgba(255, 255, 255, 0.1);
  border-color: rgba(255, 255, 255, 0.18);
  color: #e2e8f0;
}
.compare-header-strip .badge-green {
  background: rgba(16, 185, 129, 0.22);
  border-color: rgba(110, 231, 183, 0.35);
  color: #6ee7b7;
}

.vs-showdown {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: stretch;
  gap: 16px;
  margin-bottom: 24px;
}
.vs-divider-col {
  display: flex;
  align-items: center;
  justify-content: center;
}
.vs-emblem-lg {
  width: 50px;
  height: 50px;
  border-radius: 999px;
  background: linear-gradient(135deg, #0f172a, #1e293b);
  color: #ffffff;
  font-size: 0.95rem;
  font-weight: 900;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.28);
  border: 3px solid #ffffff;
}

.product-hero-card {
  background: var(--surface);
  border: 2px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 22px 22px 20px;
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
  position: relative;
}
.product-hero-card.is-winner {
  border-color: var(--emerald);
  box-shadow: 0 10px 30px rgba(5, 150, 105, 0.12);
}

.card-ribbon-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.winner-ribbon {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: linear-gradient(135deg, #059669, #047857);
  color: #ffffff;
  font-size: 0.78rem;
  font-weight: 800;
  padding: 5px 12px;
  border-radius: 999px;
  box-shadow: 0 3px 10px rgba(5, 150, 105, 0.28);
}
.challenger-ribbon {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: var(--surface-alt);
  color: var(--text-secondary);
  border: 1px solid var(--border-strong);
  font-size: 0.78rem;
  font-weight: 700;
  padding: 4px 11px;
  border-radius: 999px;
}
.side-tag-a {
  font-size: 0.76rem;
  font-weight: 800;
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--blue-soft);
  color: var(--blue-dark);
}
.side-tag-b {
  font-size: 0.76rem;
  font-weight: 800;
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--orange-soft);
  color: var(--orange-dark);
}

.prod-photo-box {
  width: 212px;
  height: 212px;
  margin: 2px auto;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.06);
  overflow: hidden;
}
.prod-photo-box img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
.prod-photo-fallback {
  background: var(--surface-alt);
  color: var(--muted);
  font-size: 0.85rem;
  font-weight: 700;
  text-align: center;
}

.prod-title-block {
  text-align: center;
}
.prod-title-block h2 {
  margin: 0 0 6px;
  font-size: 1.15rem;
  font-weight: 900;
  color: var(--navy-900);
  line-height: 1.35;
}
.prod-hook {
  margin: 0;
  font-size: 0.86rem;
  color: var(--text-secondary);
  font-weight: 600;
}

.micro-specs {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
}
.micro-spec-chip {
  font-size: 0.77rem;
  font-weight: 700;
  padding: 4px 9px;
  border-radius: 8px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  color: var(--text-secondary);
}

/* 온톨로지 종합점수 바 */
.score-meter {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 11px 14px;
}
.score-meter-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 6px;
}
.score-label {
  font-size: 0.8rem;
  font-weight: 700;
  color: var(--muted);
}
.score-num {
  font-size: 1.05rem;
  font-weight: 900;
  color: var(--navy-900);
}
.score-track {
  width: 100%;
  height: 9px;
  background: #e2e8f0;
  border-radius: 999px;
  overflow: hidden;
}
.score-fill-a {
  height: 100%;
  background: linear-gradient(90deg, #3b82f6, #1d4ed8);
  border-radius: 999px;
  transition: width 0.25s ease;
}
.score-fill-b {
  height: 100%;
  background: linear-gradient(90deg, #fb923c, #ea580c);
  border-radius: 999px;
  transition: width 0.25s ease;
}

/* 가격 & CTA */
.price-cta-box {
  border-top: 1px solid var(--border);
  padding-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.price-row-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.price-label {
  font-size: 0.8rem;
  font-weight: 700;
  color: var(--muted);
}
.price-big {
  font-size: 1.48rem;
  font-weight: 900;
  color: var(--navy-900);
  letter-spacing: -0.02em;
}
.price-expired {
  color: #b45309;
  font-weight: 700;
  font-size: 0.86rem;
  line-height: 1.45;
}
.tco-mini-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: var(--surface-alt);
  border-radius: 10px;
  padding: 8px 12px;
  font-size: 0.84rem;
}
.tco-mini-line strong {
  color: var(--navy-900);
  font-size: 0.94rem;
}

.btn, .btn-affiliate, .btn-affiliate-b, .btn-disabled {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 13px 18px;
  border-radius: 12px;
  font-size: 0.96rem;
  font-weight: 800;
  text-align: center;
  border: none;
  cursor: pointer;
  transition: transform 0.14s, box-shadow 0.14s, background 0.14s;
}
.btn-full {
  width: 100%;
}
.btn {
  background: var(--blue);
  color: #ffffff;
}
.btn:hover {
  background: var(--blue-dark);
  text-decoration: none;
}
.btn-affiliate {
  background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
  color: #ffffff;
  box-shadow: 0 6px 18px rgba(37, 99, 235, 0.3);
}
.btn-affiliate:hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 22px rgba(37, 99, 235, 0.4);
  text-decoration: none;
}
.btn-affiliate-b {
  background: linear-gradient(135deg, #f97316 0%, #ea580c 100%);
  color: #ffffff;
  box-shadow: 0 6px 18px rgba(234, 88, 12, 0.3);
}
.btn-affiliate-b:hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 22px rgba(234, 88, 12, 0.4);
  text-decoration: none;
}
.btn-disabled {
  background: #e2e8f0;
  color: #64748b;
  cursor: not-allowed;
}

/* 8. 3초 결론 — 페르소나 추천 2단 카드 */
.persona-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 22px;
  box-shadow: var(--shadow);
  border-top: 4px solid var(--blue);
}
.persona-card.persona-b {
  border-top-color: var(--orange-bright);
}
.persona-card h3 {
  margin: 0 0 8px;
  font-size: 1.08rem;
  font-weight: 900;
  color: var(--navy-900);
}
.persona-highlight {
  background: var(--blue-soft);
  color: #1e40af;
  border-radius: 10px;
  padding: 10px 13px;
  font-size: 0.88rem;
  font-weight: 700;
  margin-bottom: 12px;
}
.persona-card.persona-b .persona-highlight {
  background: var(--orange-soft);
  color: #9a3412;
}
.persona-list {
  margin: 0 0 14px;
  padding-left: 18px;
  font-size: 0.9rem;
  color: var(--text-secondary);
}
.persona-list li {
  margin-bottom: 6px;
}
.buy-check-pill {
  background: var(--amber-soft);
  border: 1px solid var(--amber-border);
  color: #92400e;
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 0.83rem;
  font-weight: 600;
}

/* 9. 실시간 계산기 + SVG 차트 대시보드 */
.calc-panel {
  background: var(--surface);
  border: 2px solid #dbeafe;
  border-radius: var(--radius-lg);
  padding: 24px;
  margin: 24px 0;
  box-shadow: var(--shadow);
}
.calc-panel h2 {
  margin: 0 0 6px;
  font-size: 1.28rem;
  font-weight: 900;
  color: var(--navy-900);
}

.control-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-top: 16px;
}
.field {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.field label {
  font-size: 0.86rem;
  font-weight: 800;
  color: var(--navy-900);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.range-val {
  color: var(--blue);
  font-size: 1rem;
  font-weight: 900;
}
.field input[type="number"],
.field input[type="date"],
.field input[type="text"],
.field select {
  padding: 10px 12px;
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  font-size: 0.95rem;
  font-weight: 600;
  background: #ffffff;
  color: var(--text);
}
.field input[type="range"] {
  width: 100%;
  accent-color: var(--blue);
  cursor: pointer;
}
.field-hint {
  font-size: 0.78rem;
  color: var(--muted);
}
.field-warning {
  font-size: 0.82rem;
  color: #b45309;
  font-weight: 700;
  min-height: 1.2em;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin: 18px 0;
}
.kpi-box {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 15px 16px;
}
.kpi-label {
  font-size: 0.8rem;
  color: var(--muted);
  font-weight: 700;
}
.kpi-value {
  font-size: 1.38rem;
  font-weight: 900;
  margin-top: 4px;
  color: var(--navy-900);
  letter-spacing: -0.02em;
}
.kpi-sub {
  font-size: 0.8rem;
  color: var(--emerald-dark);
  font-weight: 700;
  margin-top: 3px;
}

.charts-grid {
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 18px;
  margin-top: 18px;
}
.chart-card {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 16px 16px 12px;
}
.chart-card h3 {
  margin: 0 0 10px;
  font-size: 0.96rem;
  font-weight: 800;
  color: var(--navy-900);
}
.svg-container {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 10px;
}

/* 10. 테이블, 장단점, 체크리스트 */
.table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.92rem;
}
th, td {
  padding: 13px 15px;
  border-bottom: 1px solid var(--border);
  text-align: left;
  vertical-align: middle;
}
th {
  background: var(--surface-alt);
  font-weight: 800;
  color: var(--navy-900);
}
tr:last-child td {
  border-bottom: none;
}
tr.row-highlight td {
  background: #f8fbff;
}

.pros-cons-list {
  list-style: none;
  margin: 8px 0 14px;
  padding: 0;
}
.pros-cons-list li {
  position: relative;
  padding-left: 22px;
  margin-bottom: 7px;
  font-size: 0.9rem;
  color: var(--text-secondary);
}
.pros-cons-list.is-pros li::before {
  content: "✓";
  position: absolute;
  left: 0;
  top: 0;
  color: var(--emerald);
  font-weight: 900;
}
.pros-cons-list.is-cons li::before {
  content: "!";
  position: absolute;
  left: 2px;
  top: 0;
  color: var(--amber);
  font-weight: 900;
}

.checklist-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 20px;
  box-shadow: var(--shadow-sm);
}
.check-num {
  display: inline-block;
  font-size: 0.78rem;
  font-weight: 900;
  color: var(--blue);
  background: var(--blue-soft);
  padding: 3px 9px;
  border-radius: 8px;
  margin-bottom: 10px;
}
.checklist-card h3 {
  margin: 0 0 8px;
  font-size: 0.98rem;
  font-weight: 800;
  color: var(--navy-900);
}
.checklist-card p {
  margin: 0;
  font-size: 0.87rem;
  color: var(--text-secondary);
  line-height: 1.6;
}

/* 11. FAQ 아코디언 */
.faq-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.faq-item {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 0;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}
.faq-item summary {
  list-style: none;
  cursor: pointer;
  padding: 16px 20px;
  font-weight: 800;
  font-size: 0.96rem;
  color: var(--navy-900);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.faq-item summary::-webkit-details-marker {
  display: none;
}
.faq-item summary::after {
  content: "+";
  font-size: 1.25rem;
  font-weight: 700;
  color: var(--blue);
  flex-shrink: 0;
}
.faq-item[open] summary::after {
  content: "−";
}
.faq-body {
  padding: 0 20px 18px;
  font-size: 0.91rem;
  color: var(--text-secondary);
  border-top: 1px solid var(--border);
  padding-top: 14px;
  line-height: 1.65;
}

/* 12. 알림 박스 & 전월세 토스풍 대형 결과 + 게이지 바 */
.alert-box {
  padding: 14px 16px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  margin: 14px 0;
  font-size: 0.9rem;
  font-weight: 600;
}
.alert-warn {
  background: var(--red-soft);
  border-color: var(--red-border);
  color: #991b1b;
}
.alert-green {
  background: var(--emerald-soft);
  border-color: var(--emerald-border);
  color: #065f46;
}

.toss-result-hero {
  background: linear-gradient(135deg, #f8fbff 0%, #eff6ff 100%);
  border: 1px solid var(--blue-border);
  border-radius: 18px;
  padding: 22px 24px;
  margin-top: 18px;
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 20px;
  align-items: center;
}
.toss-big-label {
  font-size: 0.86rem;
  font-weight: 800;
  color: var(--blue-dark);
}
.toss-big-num {
  font-size: 2.35rem;
  font-weight: 900;
  color: var(--navy-900);
  letter-spacing: -0.03em;
  line-height: 1.15;
  margin: 4px 0 8px;
}
.toss-sub-row {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 0.88rem;
  color: var(--text-secondary);
  font-weight: 600;
}

.gauge-box {
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px;
}
.gauge-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
  font-size: 0.84rem;
  font-weight: 800;
}
.gauge-track {
  position: relative;
  height: 14px;
  background: #e2e8f0;
  border-radius: 999px;
  overflow: visible;
  margin: 10px 0 8px;
}
.gauge-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #10b981, #059669);
  transition: width 0.25s ease, background 0.25s ease;
}
.gauge-fill.is-over {
  background: linear-gradient(90deg, #f97316, #dc2626);
}
.gauge-cap-marker {
  position: absolute;
  top: -5px;
  bottom: -5px;
  width: 3px;
  background: #0f172a;
  border-radius: 2px;
}
.gauge-scale {
  display: flex;
  justify-content: space-between;
  font-size: 0.76rem;
  color: var(--muted);
  font-weight: 600;
}

/* 13. 하단 고정(Sticky) 비교 CTA 바 */
.sticky-cta-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 50;
  background: rgba(15, 23, 42, 0.95);
  backdrop-filter: blur(12px);
  border-top: 1px solid rgba(148, 163, 184, 0.25);
  padding: 10px 16px;
  box-shadow: 0 -6px 24px rgba(15, 23, 42, 0.22);
}
.sticky-cta-inner {
  max-width: 1120px;
  margin: 0 auto;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  align-items: center;
}
.sticky-slot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 12px;
  padding: 7px 10px;
  min-width: 0;
}
.sticky-info {
  min-width: 0;
  color: #f8fafc;
}
.sticky-name {
  font-size: 0.8rem;
  font-weight: 800;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sticky-meta {
  font-size: 0.74rem;
  color: #cbd5e1;
}
.sticky-btn {
  padding: 8px 14px;
  border-radius: 9px;
  font-size: 0.82rem;
  font-weight: 800;
  white-space: nowrap;
  flex-shrink: 0;
  color: #ffffff;
}
.sticky-btn-a {
  background: var(--blue);
}
.sticky-btn-a:hover {
  background: var(--blue-dark);
  text-decoration: none;
}
.sticky-btn-b {
  background: var(--orange);
}
.sticky-btn-b:hover {
  background: var(--orange-dark);
  text-decoration: none;
}

/* 14. 출처 & 푸터 */
.source-box {
  margin-top: 30px;
  padding: 18px 20px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 0.84rem;
  color: var(--muted);
  line-height: 1.7;
}
.source-box strong {
  color: var(--navy-900);
}

.site-footer {
  border-top: 1px solid var(--border);
  background: var(--surface);
  margin-top: 44px;
  padding: 28px 20px;
  font-size: 0.85rem;
  color: var(--muted);
}
.footer-inner {
  max-width: 1120px;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 16px;
}
.footer-links {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-weight: 600;
}
.footer-links a {
  color: var(--text-secondary);
}

/* 15. 반응형 모바일 최적화 (390px 포함) */
@media (max-width: 880px) {
  .trust-strip,
  .grid-2,
  .grid-3,
  .kpi-grid,
  .control-grid,
  .charts-grid,
  .toss-result-hero {
    grid-template-columns: 1fr;
  }
  .vs-showdown {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  .vs-divider-col {
    margin: -6px 0;
  }
  .hero-dark {
    padding: 28px 20px 24px;
  }
  .hero-dark h1 {
    font-size: 1.48rem;
  }
  .compare-header-strip h1 {
    font-size: 1.3rem;
  }
  .prod-photo-box {
    width: 176px;
    height: 176px;
  }
  .toss-big-num {
    font-size: 1.88rem;
  }
}

@media (max-width: 520px) {
  .container {
    padding: 14px 12px 48px;
  }
  .header-inner {
    padding: 10px 12px;
    gap: 8px;
  }
  .brand {
    font-size: 1.02rem;
  }
  .nav-links {
    gap: 2px;
    font-size: 0.78rem;
  }
  .nav-links a {
    padding: 4px 7px;
  }
  .hero-dark {
    padding: 22px 16px 20px;
    border-radius: 16px;
  }
  .hero-dark h1 {
    font-size: 1.32rem;
  }
  .hero-dark .hero-sub {
    font-size: 0.9rem;
    margin-bottom: 18px;
  }
  .hero-actions {
    flex-direction: column;
    margin-bottom: 18px;
  }
  .btn-hero-primary, .btn-hero-ghost {
    width: 100%;
    justify-content: center;
    padding: 11px 14px;
    font-size: 0.9rem;
  }
  .compare-header-strip {
    padding: 18px 16px;
    border-radius: 16px;
  }
  .compare-header-strip h1 {
    font-size: 1.18rem;
  }
  .product-hero-card, .persona-card, .calc-panel, .card, .editorial-section {
    padding: 16px 14px;
  }
  .matchup-card {
    padding: 14px 12px;
  }
  .hub-photo-box {
    width: 86px;
    height: 86px;
    padding: 6px;
  }
  .matchup-stage {
    padding: 10px 6px;
    gap: 4px;
  }
  .vs-emblem {
    width: 30px;
    height: 30px;
    font-size: 0.7rem;
  }
  .price-big {
    font-size: 1.28rem;
  }
  .sticky-cta-inner {
    gap: 6px;
  }
  .sticky-slot {
    padding: 6px 8px;
    gap: 6px;
  }
  .sticky-meta {
    display: none;
  }
  .sticky-btn {
    padding: 7px 10px;
    font-size: 0.75rem;
  }
  body.has-sticky-bar {
    padding-bottom: 74px;
  }
}
"""


def build_js() -> str:
    """Python calculator.py와 동일한 규칙 기반 실시간 인터랙티브 연산기 + SVG 차트 재렌더링 JS."""
    return r"""/* OntoCalc & Check — 오프라인 규칙 기반 인터랙티브 연산기 & 실시간 SVG 차트 (외부 의존성 0건) */
(function () {
  "use strict";

  function roundHalfUp(val) {
    if (val >= 0) {
      return Math.floor(val + 0.5);
    }
    return -Math.floor(-val + 0.5);
  }

  function round1(val) {
    return roundHalfUp(val * 10) / 10;
  }

  function round2(val) {
    return roundHalfUp(val * 100) / 100;
  }

  function fmtKrw(val) {
    if (val === null || val === undefined || Number.isNaN(val)) {
      return "가격 숨김(만료)";
    }
    return Math.round(val).toLocaleString("ko-KR") + "원";
  }

  function fmtManwonShort(val) {
    var abs = Math.abs(Math.round(val));
    if (abs >= 10000) {
      var man = abs / 10000.0;
      return (man >= 100 ? Math.round(man).toLocaleString("ko-KR") : man.toFixed(1)) + "만";
    }
    return abs.toLocaleString("ko-KR");
  }

  function escSvg(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /* 이미지 깨짐 대비 깔끔한 폴백 핸들러 (사전 실패·지연 실패 모두 대응) */
  function initImageFallbacks() {
    var imgs = document.querySelectorAll("img[data-fallback-label]");
    function applyFallback(img) {
      if (img.getAttribute("data-fallback-done")) return;
      img.setAttribute("data-fallback-done", "1");
      var label = img.getAttribute("data-fallback-label") || "제품 이미지";
      var parent = img.parentElement;
      if (parent) {
        parent.classList.add("prod-photo-fallback");
        img.style.display = "none";
        var span = document.createElement("span");
        span.textContent = label;
        parent.appendChild(span);
      }
    }
    imgs.forEach(function (img) {
      img.addEventListener("error", function () {
        applyFallback(img);
      });
      if (img.complete && img.naturalWidth === 0) {
        applyFallback(img);
      }
    });
  }

  /* 날짜 입력 공통 가드레일: YYYY-MM-DD만 허용, 범위 밖 값은 절대 비우지 않고 안내만 표시 */
  function attachDateGuard(inputEl, messageEl) {
    if (!inputEl) return;
    inputEl.setAttribute("min", "1900-01-01");
    inputEl.setAttribute("max", "2099-12-31");

    function validateDateInput() {
      var val = (inputEl.value || "").trim();
      if (!val) {
        if (messageEl) messageEl.textContent = "";
        return;
      }
      if (!/^\d{4}-\d{2}-\d{2}$/.test(val)) {
        inputEl.value = "";
        if (messageEl) {
          messageEl.textContent = "날짜 형식은 YYYY-MM-DD(연도 4자리-월 2자리-일 2자리)로 입력해 주세요.";
        }
        return;
      }
      if (val < "1900-01-01" || val > "2099-12-31") {
        /* 범위 밖 날짜는 입력 중이던 연·월이 지워지지 않도록 값을 비우지 않고 안내만 표시 */
        if (messageEl) {
          messageEl.textContent = "입력하신 날짜(" + val + ")는 권장 범위(1900-01-01 ~ 2099-12-31)를 벗어났습니다. 연도를 확인해 주세요.";
        }
        return;
      }
      if (messageEl) messageEl.textContent = "";
    }

    inputEl.addEventListener("change", validateDateInput);
    inputEl.addEventListener("blur", validateDateInput);
  }

  /* 1. 메인 허브 카테고리 필터 */
  function initCategoryFilter() {
    var btns = document.querySelectorAll("[data-filter-category]");
    var cards = document.querySelectorAll("[data-card-category]");
    if (!btns.length || !cards.length) return;

    btns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var target = btn.getAttribute("data-filter-category");
        btns.forEach(function (b) {
          b.classList.remove("active");
        });
        btn.classList.add("active");
        cards.forEach(function (card) {
          var cat = card.getAttribute("data-card-category");
          card.style.display = target === "all" || cat === target ? "" : "none";
        });
      });
    });
  }

  /* 2. 비교 페이지 실시간 인터랙티브 계산기 (engine/calculator.py 와 동일 공식) */
  function estimateMonthlyElectricity(wattW, dailyHours, daysPerMonth, marginalRate, rules) {
    var elec = rules.electricity_residential_low_voltage;
    var monthlyKwh = round2((wattW * dailyHours * daysPerMonth) / 1000.0);
    var unitTotal = marginalRate + elec.climate_fee_krw_per_kwh + elec.fuel_adjustment_krw_per_kwh;
    var subtotal = monthlyKwh * unitTotal;
    var vat = subtotal * elec.vat_rate;
    var fund = subtotal * elec.fund_rate;
    var bill = roundHalfUp(subtotal + vat + fund);
    return {
      monthly_kwh: monthlyKwh,
      monthly_bill_krw: bill
    };
  }

  function calcProductMetrics(prod, rules, dailyHours, daysPerMonth, marginalRate) {
    var tcoCfg = rules.tco_and_score;
    var catCfg = tcoCfg.categories[prod.category];
    var weights = tcoCfg.score_weights;
    var activeMonths = catCfg.active_months_per_year;
    var horizonYears = tcoCfg.horizon_years;

    var elecRes = estimateMonthlyElectricity(prod.watt_w, dailyHours, daysPerMonth, marginalRate, rules);
    var monthlyElec = elecRes.monthly_bill_krw;
    var annualElec = monthlyElec * activeMonths;
    var annualFilter = prod.annual_filter_krw;
    var annualRunning = annualElec + annualFilter;
    var running3yr = annualRunning * horizonYears;
    var priceKrw = prod.price_valid && prod.price_krw !== null ? prod.price_krw : null;
    var tco3yr = priceKrw !== null ? priceKrw + running3yr : null;

    var scorePower = Math.max(0, Math.min(weights.power_efficiency, weights.power_efficiency * (1 - prod.watt_w / catCfg.ref_watt_w)));
    var scoreCost = Math.max(0, Math.min(weights.running_cost, weights.running_cost * (1 - annualRunning / catCfg.ref_annual_running_krw)));
    var noiseExcess = Math.max(0, prod.noise_db - catCfg.ref_noise_min_db);
    var scoreNoise = Math.max(0, Math.min(weights.low_noise, weights.low_noise * (1 - noiseExcess / catCfg.ref_noise_span_db)));
    var scoreMaint = annualFilter === 0
      ? weights.maintenance_ease
      : Math.max(1.0, Math.min(weights.maintenance_ease, weights.maintenance_ease * (1 - annualFilter / 100000.0)));

    return {
      active_months: activeMonths,
      monthly_kwh: elecRes.monthly_kwh,
      monthly_electricity_krw: monthlyElec,
      annual_electricity_krw: annualElec,
      annual_running_krw: annualRunning,
      running_3yr_krw: running3yr,
      price_krw: priceKrw,
      tco_3yr_krw: tco3yr,
      ontology_score: round1(scorePower + scoreCost + scoreNoise + scoreMaint)
    };
  }

  function buildCumSvg(prodA, prodB, ma, mb) {
    var bothPriced = ma.price_krw !== null && mb.price_krw !== null;
    var points = bothPriced
      ? [
          { label: "초기(0년)", a: ma.price_krw, b: mb.price_krw },
          { label: "1년차", a: ma.price_krw + ma.annual_running_krw, b: mb.price_krw + mb.annual_running_krw },
          { label: "2년차", a: ma.price_krw + ma.annual_running_krw * 2, b: mb.price_krw + mb.annual_running_krw * 2 },
          { label: "3년차", a: ma.price_krw + ma.annual_running_krw * 3, b: mb.price_krw + mb.annual_running_krw * 3 }
        ]
      : [
          { label: "1년차", a: ma.annual_running_krw, b: mb.annual_running_krw },
          { label: "2년차", a: ma.annual_running_krw * 2, b: mb.annual_running_krw * 2 },
          { label: "3년차", a: ma.annual_running_krw * 3, b: mb.annual_running_krw * 3 }
        ];
    var subtitle = bothPriced
      ? "초기 기기값 + 연도별 누적 유지비 (원)"
      : "가격 만료로 1~3년 누적 유지비(전기+필터) 기준 표시";

    var maxVal = 10000;
    points.forEach(function (pt) {
      if (pt.a > maxVal) maxVal = pt.a;
      if (pt.b > maxVal) maxVal = pt.b;
    });
    var niceStep = Math.max(10000, Math.ceil(maxVal / 40000) * 10000);
    var yMax = niceStep * 4;

    var w = 600, h = 290, padL = 58, padR = 22, padT = 54, padB = 42;
    var plotW = w - padL - padR;
    var plotH = h - padT - padB;
    function yOf(v) { return padT + plotH - (v / yMax) * plotH; }

    var out = [];
    out.push('<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="1년차에서 3년차 누적 비용 비교 차트" style="width:100%;height:auto;display:block;">');
    out.push('<circle cx="' + (padL + 6) + '" cy="18" r="5" fill="#2563eb"/>');
    out.push('<text x="' + (padL + 16) + '" y="22" font-size="11.5" font-weight="700" fill="#0f172a">A ' + escSvg(prodA.type) + ' (' + escSvg(prodA.short_name) + ')</text>');
    out.push('<circle cx="' + (padL + 275) + '" cy="18" r="5" fill="#f97316"/>');
    out.push('<text x="' + (padL + 285) + '" y="22" font-size="11.5" font-weight="700" fill="#0f172a">B ' + escSvg(prodB.type) + ' (' + escSvg(prodB.short_name) + ')</text>');
    out.push('<text x="' + padL + '" y="38" font-size="10.5" fill="#64748b">' + escSvg(subtitle) + '</text>');

    for (var i = 0; i <= 4; i++) {
      var gv = niceStep * i;
      var gy = yOf(gv);
      var lbl = gv === 0 ? "0" : Math.round(gv / 10000) + "만";
      out.push('<line x1="' + padL + '" y1="' + gy.toFixed(1) + '" x2="' + (w - padR) + '" y2="' + gy.toFixed(1) + '" stroke="#e2e8f0" stroke-dasharray="4 4" stroke-width="1"/>');
      out.push('<text x="' + (padL - 8) + '" y="' + (gy + 4).toFixed(1) + '" text-anchor="end" font-size="11" fill="#64748b">' + lbl + '</text>');
    }

    var slotW = plotW / points.length;
    var barW = Math.min(38, slotW * 0.28);
    var gap = 6;
    var ptsA = [], ptsB = [], bars = [];

    points.forEach(function (pt, idx) {
      var cx = padL + slotW * (idx + 0.5);
      var xa = cx - barW - gap / 2;
      var xb = cx + gap / 2;
      var ya = yOf(pt.a);
      var yb = yOf(pt.b);
      var ha = Math.max(2, padT + plotH - ya);
      var hb = Math.max(2, padT + plotH - yb);
      ptsA.push((xa + barW / 2).toFixed(1) + "," + ya.toFixed(1));
      ptsB.push((xb + barW / 2).toFixed(1) + "," + yb.toFixed(1));

      bars.push('<rect x="' + xa.toFixed(1) + '" y="' + ya.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + ha.toFixed(1) + '" rx="5" fill="#2563eb" opacity="0.9"/>');
      bars.push('<rect x="' + xb.toFixed(1) + '" y="' + yb.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + hb.toFixed(1) + '" rx="5" fill="#f97316" opacity="0.9"/>');
      bars.push('<text x="' + (xa + barW / 2).toFixed(1) + '" y="' + Math.max(padT - 4, ya - 6).toFixed(1) + '" text-anchor="middle" font-size="10.5" font-weight="700" fill="#1d4ed8">' + fmtManwonShort(pt.a) + '</text>');
      bars.push('<text x="' + (xb + barW / 2).toFixed(1) + '" y="' + Math.max(padT - 4, yb - 6).toFixed(1) + '" text-anchor="middle" font-size="10.5" font-weight="700" fill="#c2410c">' + fmtManwonShort(pt.b) + '</text>');
      bars.push('<text x="' + cx.toFixed(1) + '" y="' + (h - 14) + '" text-anchor="middle" font-size="12" font-weight="700" fill="#334155">' + escSvg(pt.label) + '</text>');
    });

    out.push('<polyline points="' + ptsA.join(" ") + '" fill="none" stroke="#1d4ed8" stroke-width="2" stroke-dasharray="3 3" opacity="0.55"/>');
    out.push('<polyline points="' + ptsB.join(" ") + '" fill="none" stroke="#ea580c" stroke-width="2" stroke-dasharray="3 3" opacity="0.55"/>');
    out.push(bars.join(""));
    out.push("</svg>");
    return out.join("");
  }

  function buildStackSvg(prodA, prodB, ma, mb) {
    var bothPriced = ma.price_krw !== null && mb.price_krw !== null;
    var pa = bothPriced ? ma.price_krw : 0;
    var pb = bothPriced ? mb.price_krw : 0;
    var ea = ma.annual_electricity_krw * 3;
    var eb = mb.annual_electricity_krw * 3;
    var fa = prodA.annual_filter_krw * 3;
    var fb = prodB.annual_filter_krw * 3;
    var ta = pa + ea + fa;
    var tb = pb + eb + fb;
    var maxT = Math.max(10000, ta, tb);

    var w = 600, h = 210, barX = 18, barMaxW = 450;
    var rows = [
      { title: "A " + prodA.type + " · " + prodA.short_name, p: pa, e: ea, f: fa, t: ta, y: 54 },
      { title: "B " + prodB.type + " · " + prodB.short_name, p: pb, e: eb, f: fb, t: tb, y: 134 }
    ];

    var out = [];
    out.push('<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="3년 총비용 구성 스택 바 차트" style="width:100%;height:auto;display:block;">');
    out.push('<rect x="18" y="10" width="11" height="11" rx="3" fill="#1e293b"/>');
    out.push('<text x="34" y="20" font-size="11.5" font-weight="600" fill="#334155">초기 기기값</text>');
    out.push('<rect x="116" y="10" width="11" height="11" rx="3" fill="#2563eb"/>');
    out.push('<text x="132" y="20" font-size="11.5" font-weight="600" fill="#334155">3년 전기요금</text>');
    out.push('<rect x="224" y="10" width="11" height="11" rx="3" fill="#f59e0b"/>');
    out.push('<text x="240" y="20" font-size="11.5" font-weight="600" fill="#334155">3년 필터·소모품비</text>');

    rows.forEach(function (r) {
      var wp = (r.p / maxT) * barMaxW;
      var we = (r.e / maxT) * barMaxW;
      var wf = (r.f / maxT) * barMaxW;
      out.push('<text x="' + barX + '" y="' + (r.y - 8) + '" font-size="12.5" font-weight="700" fill="#0f172a">' + escSvg(r.title) + '</text>');
      out.push('<rect x="' + barX + '" y="' + r.y + '" width="' + barMaxW + '" height="28" rx="7" fill="#f1f5f9"/>');
      var cur = barX;
      if (wp > 0) {
        out.push('<rect x="' + cur.toFixed(1) + '" y="' + r.y + '" width="' + Math.max(2, wp).toFixed(1) + '" height="28" rx="4" fill="#1e293b"/>');
        cur += wp;
      }
      if (we > 0) {
        out.push('<rect x="' + cur.toFixed(1) + '" y="' + r.y + '" width="' + Math.max(2, we).toFixed(1) + '" height="28" rx="4" fill="#2563eb"/>');
        cur += we;
      }
      if (wf > 0) {
        out.push('<rect x="' + cur.toFixed(1) + '" y="' + r.y + '" width="' + Math.max(2, wf).toFixed(1) + '" height="28" rx="4" fill="#f59e0b"/>');
      }
      out.push('<text x="' + (barX + barMaxW + 10) + '" y="' + (r.y + 19) + '" font-size="13" font-weight="800" fill="#0f172a">' + fmtKrw(r.t) + '</text>');
      var detail = bothPriced
        ? "기기 " + fmtKrw(r.p) + " + 전기 " + fmtKrw(r.e) + " + 필터 " + fmtKrw(r.f)
        : "3년 전기 " + fmtKrw(r.e) + " + 3년 필터 " + fmtKrw(r.f) + " (기기값 만료 숨김)";
      out.push('<text x="' + barX + '" y="' + (r.y + 45) + '" font-size="11" fill="#64748b">' + escSvg(detail) + '</text>');
    });

    out.push("</svg>");
    return out.join("");
  }

  function initCompareCalculator() {
    var payloadEl = document.getElementById("ontocalc-payload");
    if (!payloadEl) return;

    var payload = JSON.parse(payloadEl.textContent);
    var hoursInput = document.getElementById("input-daily-hours");
    var hoursValEl = document.getElementById("val-daily-hours");
    var daysInput = document.getElementById("input-days-month");
    var daysValEl = document.getElementById("val-days-month");
    var rateInput = document.getElementById("input-marginal-rate");

    if (!hoursInput || !daysInput || !rateInput) return;

    function setText(id, text) {
      var el = document.getElementById(id);
      if (el) el.textContent = text;
    }

    function recalc() {
      var hours = Math.max(1, Math.min(24, parseFloat(hoursInput.value) || 8));
      var days = Math.max(1, Math.min(31, parseInt(daysInput.value, 10) || 30));
      var rate = Math.max(50, Math.min(600, parseFloat(rateInput.value) || 214.6));

      if (hoursValEl) hoursValEl.textContent = hours + "시간";
      if (daysValEl) daysValEl.textContent = days + "일";

      var ma = calcProductMetrics(payload.prod_a, payload.rules, hours, days, rate);
      var mb = calcProductMetrics(payload.prod_b, payload.rules, hours, days, rate);

      setText("a-monthly-kwh", ma.monthly_kwh.toFixed(2) + " kWh");
      setText("b-monthly-kwh", mb.monthly_kwh.toFixed(2) + " kWh");
      setText("a-monthly-elec", fmtKrw(ma.monthly_electricity_krw));
      setText("b-monthly-elec", fmtKrw(mb.monthly_electricity_krw));
      setText("a-annual-run", fmtKrw(ma.annual_running_krw));
      setText("b-annual-run", fmtKrw(mb.annual_running_krw));
      setText("a-run-3yr", fmtKrw(ma.running_3yr_krw));
      setText("b-run-3yr", fmtKrw(mb.running_3yr_krw));
      setText("a-tco-3yr", ma.tco_3yr_krw !== null ? fmtKrw(ma.tco_3yr_krw) : "가격 숨김(만료)");
      setText("b-tco-3yr", mb.tco_3yr_krw !== null ? fmtKrw(mb.tco_3yr_krw) : "가격 숨김(만료)");
      setText("a-hero-tco", ma.tco_3yr_krw !== null ? fmtKrw(ma.tco_3yr_krw) : fmtKrw(ma.running_3yr_krw) + " (유지비)");
      setText("b-hero-tco", mb.tco_3yr_krw !== null ? fmtKrw(mb.tco_3yr_krw) : fmtKrw(mb.running_3yr_krw) + " (유지비)");

      setText("a-score", ma.ontology_score.toFixed(1) + "점");
      setText("b-score", mb.ontology_score.toFixed(1) + "점");
      setText("a-hero-score", ma.ontology_score.toFixed(1) + " / 100점");
      setText("b-hero-score", mb.ontology_score.toFixed(1) + " / 100점");

      var barA = document.getElementById("a-score-bar");
      var barB = document.getElementById("b-score-bar");
      if (barA) barA.style.width = Math.max(5, Math.min(100, ma.ontology_score)) + "%";
      if (barB) barB.style.width = Math.max(5, Math.min(100, mb.ontology_score)) + "%";

      var monthlyElecDiff = Math.abs(ma.monthly_electricity_krw - mb.monthly_electricity_krw);
      var run3yrDiff = Math.abs(ma.running_3yr_krw - mb.running_3yr_krw);
      setText("kpi-monthly-diff", fmtKrw(monthlyElecDiff));
      setText("kpi-3yr-diff", ma.tco_3yr_krw !== null && mb.tco_3yr_krw !== null
        ? fmtKrw(Math.abs(ma.tco_3yr_krw - mb.tco_3yr_krw))
        : fmtKrw(run3yrDiff) + " (유지비)");

      var beEl = document.getElementById("kpi-breakeven");
      var beSummaryEl = document.getElementById("breakeven-summary");
      if (ma.price_krw !== null && mb.price_krw !== null) {
        var activeMonths = ma.active_months;
        var actA = ma.annual_running_krw / activeMonths;
        var actB = mb.annual_running_krw / activeMonths;
        if (ma.price_krw === mb.price_krw) {
          if (beEl) beEl.textContent = "0.0가동개월";
          if (beSummaryEl) beSummaryEl.textContent = "두 모델의 초기 기기 가격이 같아 첫 달부터 유지비가 적은 모델이 유리합니다.";
        } else {
          var aExp = ma.price_krw > mb.price_krw;
          var expName = aExp ? payload.prod_a.name : payload.prod_b.name;
          var cheapName = aExp ? payload.prod_b.name : payload.prod_a.name;
          var priceGap = Math.abs(ma.price_krw - mb.price_krw);
          var monthlyGain = aExp ? (actB - actA) : (actA - actB);
          if (monthlyGain > 0) {
            var beMonths = round1(priceGap / monthlyGain);
            if (beEl) beEl.textContent = beMonths.toFixed(1) + "가동개월";
            if (beSummaryEl) {
              beSummaryEl.textContent = expName + "이(가) 초기 가격 " + priceGap.toLocaleString("ko-KR")
                + "원 더 높지만, 가동월당 유지비 절감으로 약 " + beMonths.toFixed(1) + "가동개월 사용 시 초기 가격 차이를 회수합니다.";
            }
          } else {
            if (beEl) beEl.textContent = "회수 불필요";
            if (beSummaryEl) {
              beSummaryEl.textContent = cheapName + "이(가) 초기 가격과 연간 유지비 모두 같거나 낮아 별도 손익분기 기간 없이 비용 측면에서 유리합니다.";
            }
          }
        }
      }

      /* 실시간 SVG 차트 2종 재렌더링 */
      var cumWrap = document.getElementById("svg-cum-chart");
      if (cumWrap) cumWrap.innerHTML = buildCumSvg(payload.prod_a, payload.prod_b, ma, mb);
      var stackWrap = document.getElementById("svg-stack-chart");
      if (stackWrap) stackWrap.innerHTML = buildStackSvg(payload.prod_a, payload.prod_b, ma, mb);
    }

    hoursInput.addEventListener("input", recalc);
    daysInput.addEventListener("input", recalc);
    rateInput.addEventListener("input", recalc);
    rateInput.addEventListener("change", recalc);
  }

  /* 3. 전월세 전환 계산기 + 법정 상한 게이지 바 */
  function initJeonseWolseCalculator() {
    var payloadEl = document.getElementById("jw-payload");
    if (!payloadEl) return;

    var jwRules = JSON.parse(payloadEl.textContent);
    var jeonseEl = document.getElementById("jw-jeonse");
    var depositEl = document.getElementById("jw-deposit");
    var baseRateEl = document.getElementById("jw-base-rate");
    var customRateEl = document.getElementById("jw-custom-rate");
    var contractDateEl = document.getElementById("contract-date");
    var contractDateMsg = document.getElementById("contract-date-msg");

    attachDateGuard(contractDateEl, contractDateMsg);

    var revDepositEl = document.getElementById("rev-deposit");
    var revRentEl = document.getElementById("rev-rent");
    var revRateEl = document.getElementById("rev-rate");

    function recalcForward() {
      var jeonse = Math.max(0, (parseFloat(jeonseEl.value) || 0) * 10000);
      var targetDep = Math.max(0, (parseFloat(depositEl.value) || 0) * 10000);
      var baseRate = Math.max(0, parseFloat(baseRateEl.value) || 0);
      var legalMax = round2(Math.min(jwRules.legal_cap_percent, baseRate + jwRules.legal_addon_percent));

      var customRaw = (customRateEl.value || "").trim();
      var appliedRate = customRaw === "" ? legalMax : Math.max(0.1, round2(parseFloat(customRaw) || legalMax));
      var principal = Math.max(0, jeonse - targetDep);
      var monthlyRent = roundHalfUp(principal * (appliedRate / 100.0) / 12.0);
      var legalMaxRent = roundHalfUp(principal * (legalMax / 100.0) / 12.0);

      document.getElementById("jw-out-legal-rate").textContent = legalMax.toFixed(2) + "%";
      document.getElementById("jw-out-applied-rate").textContent = appliedRate.toFixed(2) + "%";
      document.getElementById("jw-out-monthly").textContent = fmtKrw(monthlyRent);
      document.getElementById("jw-out-annual").textContent = fmtKrw(monthlyRent * 12);
      document.getElementById("jw-out-2yr").textContent = fmtKrw(monthlyRent * 24);

      /* 법정 상한 게이지 바 업데이트 (최대 스케일 10% 또는 적용율+2%) */
      var scaleMax = Math.max(10.0, legalMax + 2.0, appliedRate + 1.0);
      var fillPct = Math.max(3, Math.min(100, (appliedRate / scaleMax) * 100));
      var capPct = Math.max(5, Math.min(98, (legalMax / scaleMax) * 100));
      var fillEl = document.getElementById("jw-gauge-fill");
      var capEl = document.getElementById("jw-gauge-cap");
      var badgeEl = document.getElementById("jw-gauge-badge");
      if (fillEl) {
        fillEl.style.width = fillPct.toFixed(1) + "%";
        fillEl.className = appliedRate > legalMax ? "gauge-fill is-over" : "gauge-fill";
      }
      if (capEl) capEl.style.left = capPct.toFixed(1) + "%";
      if (badgeEl) {
        if (appliedRate > legalMax) {
          badgeEl.className = "badge badge-warn";
          badgeEl.textContent = "법정 상한 +" + (appliedRate - legalMax).toFixed(2) + "%p 초과";
        } else {
          badgeEl.className = "badge badge-green";
          badgeEl.textContent = "법정 상한 이내";
        }
      }

      var warnBox = document.getElementById("jw-cap-alert");
      if (appliedRate > legalMax) {
        var over = Math.max(0, monthlyRent - legalMaxRent);
        warnBox.className = "alert-box alert-warn";
        warnBox.textContent = "입력 전환율(" + appliedRate.toFixed(2) + "%)이 법정 전환율 상한(" + legalMax.toFixed(2)
          + "%)을 초과합니다. 법정 상한 기준 월세는 " + fmtKrw(legalMaxRent) + "이며, 월 " + fmtKrw(over) + " 초과 부담이 발생합니다.";
      } else {
        warnBox.className = "alert-box alert-green";
        warnBox.textContent = "적용 전환율(" + appliedRate.toFixed(2) + "%)이 법정 상한(" + legalMax.toFixed(2) + "%) 범위 이내입니다.";
      }
    }

    function recalcReverse() {
      var dep = Math.max(0, (parseFloat(revDepositEl.value) || 0) * 10000);
      var rent = Math.max(0, (parseFloat(revRentEl.value) || 0) * 10000);
      var rate = Math.max(0.1, parseFloat(revRateEl.value) || 5.0);
      var converted = roundHalfUp((rent * 12.0) / (rate / 100.0));
      var eqJeonse = dep + converted;
      document.getElementById("rev-out-converted").textContent = fmtKrw(converted);
      document.getElementById("rev-out-jeonse").textContent = fmtKrw(eqJeonse);
    }

    [jeonseEl, depositEl, baseRateEl, customRateEl].forEach(function (el) {
      if (el) el.addEventListener("input", recalcForward);
    });
    [revDepositEl, revRentEl, revRateEl].forEach(function (el) {
      if (el) el.addEventListener("input", recalcReverse);
    });

    recalcForward();
    recalcReverse();

    var waitForm = document.getElementById("pdf-waitlist-form");
    var waitResult = document.getElementById("pdf-waitlist-result");
    if (waitForm && waitResult) {
      waitForm.addEventListener("submit", function (e) {
        e.preventDefault();
        var noteInput = document.getElementById("waitlist-note");
        var summary = noteInput && noteInput.value.trim() ? " (" + noteInput.value.trim() + ")" : "";
        waitResult.className = "alert-box alert-green";
        waitResult.textContent = "맞춤 비교 리포트(₩2,900 출시 예정) 관심 등록이 브라우저에 기록되었습니다" + summary
          + ". 현재 베타 기간으로 외부 서버로 개인정보를 전송하지 않으며, 정식 오픈 시 공지 페이지에 안내됩니다.";
      });
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    initImageFallbacks();
    initCategoryFilter();
    initCompareCalculator();
    initJeonseWolseCalculator();
  });
})();
"""


def render_layout(
    title: str,
    description: str,
    body_html: str,
    config: dict[str, Any],
    rel_prefix: str = "",
    show_ftc_notice: bool = False,
    head_extra: str = "",
    sticky_cta_html: str = "",
) -> str:
    """공통 HTML 레이아웃 렌더링 (GSC/Naver 소유권 메타, 공정위 고지, 스티키 CTA 포함)."""
    site_name = config["site_name"]
    ftc_block = ""
    if show_ftc_notice and config.get("monetization_enabled", False):
        ftc_block = f'<div class="ftc-notice" role="note">{esc(config["ftc_disclosure_text"])}</div>\n'

    verification_tags: list[str] = []
    g_ver = str(config.get("google_site_verification", "") or "").strip()
    if g_ver:
        verification_tags.append(f'  <meta name="google-site-verification" content="{esc(g_ver)}">')
    n_ver = str(config.get("naver_site_verification", "") or "").strip()
    if n_ver:
        verification_tags.append(f'  <meta name="naver-site-verification" content="{esc(n_ver)}">')
    ver_block = ("\n" + "\n".join(verification_tags)) if verification_tags else ""

    head_extra_block = f"\n{head_extra}" if head_extra else ""
    body_cls = ' class="has-sticky-bar"' if sticky_cta_html else ""
    sticky_block = f"\n{sticky_cta_html}" if sticky_cta_html else ""

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(title)} | {esc(site_name)}</title>
  <meta name="description" content="{esc(description)}">{ver_block}
  <link rel="stylesheet" href="{rel_prefix}assets/style.css">{head_extra_block}
</head>
<body{body_cls}>
{ftc_block}<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="{rel_prefix}index.html"><span class="brand-mark" aria-hidden="true">O</span><span class="brand-text">Onto<span>Calc</span> &amp; Check</span></a>
    <nav class="nav-links" aria-label="주요 메뉴">
      <a href="{rel_prefix}index.html">가전 3년 TCO 비교</a>
      <a href="{rel_prefix}calc/jeonse-wolse.html">전월세 전환 계산기</a>
      <a href="{rel_prefix}about.html">계산 규칙</a>
      <a href="{rel_prefix}disclaimer.html">면책·제휴 고지</a>
    </nav>
  </div>
</header>
<main class="container">
{body_html}
</main>
<footer class="site-footer">
  <div class="footer-inner">
    <div>
      <strong>{esc(site_name)}</strong> · {esc(config["operator_name"])}<br>
      외부 추적 스크립트·광고 CDN 없이 공개 한전 요금·법령 규칙만으로 브라우저에서 즉시 계산합니다.
    </div>
    <div class="footer-links">
      <a href="{rel_prefix}about.html">소개</a>
      <a href="{rel_prefix}privacy.html">개인정보처리방침</a>
      <a href="{rel_prefix}terms.html">이용약관</a>
      <a href="{rel_prefix}disclaimer.html">면책 고지</a>
      <a href="{rel_prefix}contact.html">문의</a>
    </div>
  </div>
</footer>{sticky_block}
<script src="{rel_prefix}assets/calc.js"></script>
</body>
</html>
"""


def render_affiliate_button(
    prod: dict[str, Any],
    config: dict[str, Any],
    variant: str = "a",
    full_width: bool = False,
    label_override: str | None = None,
) -> tuple[str, bool]:
    """제휴 버튼 렌더링 및 활성 여부 반환."""
    allowed = config.get("allowed_affiliate_domains", [])
    monetization_on = bool(config.get("monetization_enabled", False))
    aff_url = prod.get("affiliate_url")
    cls_base = "btn-affiliate" if variant == "a" else "btn-affiliate-b"
    cls = f"{cls_base} btn-full" if full_width else cls_base

    if monetization_on and is_allowed_affiliate_url(aff_url, allowed):
        text = label_override or "쿠팡에서 현재가 확인 →"
        btn = (
            f'<a class="{cls}" href="{esc(aff_url)}" target="_blank" '
            f'rel="sponsored noopener noreferrer" data-affiliate="true">'
            f"{esc(text)}</a>"
        )
        return btn, True

    label = (
        "제휴 기능 일시 중지됨"
        if not monetization_on
        else "제휴 링크 승인 대기 중 (비활성)"
    )
    dis_cls = "btn-disabled btn-full" if full_width else "btn-disabled"
    return f'<button type="button" class="{dis_cls}" disabled>{esc(label)}</button>', False


def render_compare_page(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    config: dict[str, Any],
    rules: dict[str, Any],
    now_dt: datetime,
) -> tuple[str, dict[str, Any]]:
    """전환율(CRO) 극대화 7단 구성 1:1 모델 비교 정적 HTML 생성."""
    max_age = config["price_max_age_hours"]
    fresh_a = is_price_fresh(prod_a["price_checked_at"], max_age, now_dt=now_dt)
    fresh_b = is_price_fresh(prod_b["price_checked_at"], max_age, now_dt=now_dt)

    comp = compare_products(
        prod_a,
        prod_b,
        rules,
        price_valid_a=fresh_a,
        price_valid_b=fresh_b,
    )
    ma = comp["metrics_a"]
    mb = comp["metrics_b"]
    cat_cfg = rules["tco_and_score"]["categories"][prod_a["category"]]
    cat_label = cat_cfg["label"]
    elec_rules = rules["electricity_residential_low_voltage"]

    short_a = extract_short_model(prod_a)
    short_b = extract_short_model(prod_b)

    btn_a_hero, active_a = render_affiliate_button(prod_a, config, variant="a", full_width=True, label_override=f"{prod_a['type']} 쿠팡 현재가 확인 →")
    btn_b_hero, active_b = render_affiliate_button(prod_b, config, variant="b", full_width=True, label_override=f"{prod_b['type']} 쿠팡 현재가 확인 →")
    btn_a_tbl, _ = render_affiliate_button(prod_a, config, variant="a", full_width=False, label_override="쿠팡 현재가 확인")
    btn_b_tbl, _ = render_affiliate_button(prod_b, config, variant="b", full_width=False, label_override="쿠팡 현재가 확인")
    has_active_affiliate = active_a or active_b

    content = generate_pair_content(prod_a, prod_b, comp, cat_label, cat_cfg)

    winner_id = comp["cheaper_tco_id"] or comp["cheaper_running_id"]
    a_is_winner = winner_id == prod_a["id"]
    b_is_winner = winner_id == prod_b["id"]
    winner_badge_label = "✓ 3년 총비용 유리" if comp["cheaper_tco_id"] else "✓ 3년 유지비 유리"

    def render_price_block(prod: dict[str, Any], is_fresh: bool, compact: bool = False) -> str:
        checked_str = format_checked_kst(prod["price_checked_at"])
        if is_fresh:
            if compact:
                return (
                    f'<span data-product-price="{esc(prod["id"])}" data-price-rendered="true">'
                    f'<strong>{fmt_krw(prod["price_krw"])}</strong></span>'
                    f'<div class="meta-line">조회: {esc(checked_str)}</div>'
                )
            return (
                f'<div class="price-row-head">'
                f'<span class="price-label">24시간 검증 확인가</span>'
                f'<span class="price-big" data-product-price="{esc(prod["id"])}" data-price-rendered="true">{fmt_krw(prod["price_krw"])}</span>'
                f"</div>"
                f'<div class="meta-line" style="text-align:right;">조회 시각: {esc(checked_str)}</div>'
            )
        return (
            f'<span data-product-price="{esc(prod["id"])}" data-price-rendered="false" class="price-expired">'
            f'가격 확인 시각({esc(checked_str)})이 {max_age}시간을 초과해 가격 표시를 일시 중단했습니다.</span>'
        )

    be_display = (
        f"{comp['break_even_months']:.1f}가동개월"
        if comp["break_even_months"] is not None
        else ("가격 숨김(만료)" if not (fresh_a and fresh_b) else "회수 불필요")
    )
    diff_3yr_display = (
        fmt_krw(comp["tco_3yr_diff_krw"])
        if comp["tco_3yr_diff_krw"] is not None
        else f"{fmt_krw(comp['running_3yr_diff_krw'])} (유지비)"
    )

    winner_prod = prod_a if a_is_winner else (prod_b if b_is_winner else None)
    if winner_prod is not None:
        saving_man = fmt_manwon(comp["tco_3yr_diff_krw"] if comp["tco_3yr_diff_krw"] is not None else comp["running_3yr_diff_krw"])
        basis_txt = "3년 총비용(기기+전기+필터)" if comp["tco_3yr_diff_krw"] is not None else "3년 누적 유지비(전기+필터)"
        takeaway_line = (
            f"동일 하루 {comp['common_daily_hours']:.0f}시간 · 연 {cat_cfg['active_months_per_year']}개월 가동 기준, "
            f"{basis_txt}은 {winner_prod['type']}({extract_short_model(winner_prod)}) 쪽이 약 {saving_man} 유리합니다."
        )
    else:
        takeaway_line = (
            f"동일 하루 {comp['common_daily_hours']:.0f}시간 · 연 {cat_cfg['active_months_per_year']}개월 가동 기준 "
            f"월 전기요금·연간 유지비·3년 TCO를 투명하게 비교합니다."
        )

    # 만료 가격은 JS payload에서도 null로 마스킹해 HTML 소스 노출 원천 차단
    payload = {
        "rules": rules,
        "prod_a": {
            "id": prod_a["id"],
            "name": prod_a["name"],
            "short_name": short_a,
            "type": prod_a["type"],
            "category": prod_a["category"],
            "watt_w": prod_a["watt_w"],
            "annual_filter_krw": prod_a["annual_filter_krw"],
            "noise_db": prod_a["noise_db"],
            "price_valid": fresh_a,
            "price_krw": prod_a["price_krw"] if fresh_a else None,
        },
        "prod_b": {
            "id": prod_b["id"],
            "name": prod_b["name"],
            "short_name": short_b,
            "type": prod_b["type"],
            "category": prod_b["category"],
            "watt_w": prod_b["watt_w"],
            "annual_filter_krw": prod_b["annual_filter_krw"],
            "noise_db": prod_b["noise_db"],
            "price_valid": fresh_b,
            "price_krw": prod_b["price_krw"] if fresh_b else None,
        },
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    # JSON-LD FAQPage SEO 스키마
    faq_ld = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": item["q"],
                "acceptedAnswer": {"@type": "Answer", "text": item["a"]},
            }
            for item in content["faqs"]
        ],
    }
    faq_ld_script = (
        '<script type="application/ld+json">'
        + json.dumps(faq_ld, ensure_ascii=False).replace("</", "<\\/")
        + "</script>"
    )

    cum_svg = render_cum_chart_svg(prod_a, prod_b, ma, mb)
    stack_svg = render_stack_chart_svg(prod_a, prod_b, ma, mb)

    pros_a_html = "".join(f"<li>{esc(x)}</li>" for x in prod_a["pros"])
    cons_a_html = "".join(f"<li>{esc(x)}</li>" for x in prod_a["cons"])
    pros_b_html = "".join(f"<li>{esc(x)}</li>" for x in prod_b["pros"])
    cons_b_html = "".join(f"<li>{esc(x)}</li>" for x in prod_b["cons"])

    persona_a_pts = "".join(f"<li>{esc(x)}</li>" for x in content["persona_a"]["points"])
    persona_b_pts = "".join(f"<li>{esc(x)}</li>" for x in content["persona_b"]["points"])

    checklist_html = "".join(
        f"""<div class="checklist-card">
  <span class="check-num">CHECK {esc(item["num"])}</span>
  <h3>{esc(item["title"])}</h3>
  <p>{esc(item["desc"])}</p>
</div>"""
        for item in content["checklist"]
    )

    faq_html = "".join(
        f"""<details class="faq-item"{' open' if idx == 0 else ''}>
  <summary>Q{idx + 1}. {esc(item["q"])}</summary>
  <div class="faq-body">{esc(item["a"])}</div>
</details>"""
        for idx, item in enumerate(content["faqs"])
    )

    hero_tco_a = fmt_krw(ma["tco_3yr_krw"]) if ma["tco_3yr_krw"] is not None else f"{fmt_krw(ma['running_3yr_krw'])} (유지비)"
    hero_tco_b = fmt_krw(mb["tco_3yr_krw"]) if mb["tco_3yr_krw"] is not None else f"{fmt_krw(mb['running_3yr_krw'])} (유지비)"

    # 하단 고정(Sticky) 비교 CTA 바 (monetization_enabled=false 시 미렌더링)
    sticky_cta_html = ""
    if config.get("monetization_enabled", False) and has_active_affiliate:
        allowed_aff = config.get("allowed_affiliate_domains", [])
        slot_a_btn = (
            f'<a class="sticky-btn sticky-btn-a" href="{esc(prod_a["affiliate_url"])}" target="_blank" '
            f'rel="sponsored noopener noreferrer" data-affiliate="true">A 현재가</a>'
            if active_a and is_allowed_affiliate_url(prod_a.get("affiliate_url"), allowed_aff)
            else '<span class="meta-line">대기</span>'
        )
        slot_b_btn = (
            f'<a class="sticky-btn sticky-btn-b" href="{esc(prod_b["affiliate_url"])}" target="_blank" '
            f'rel="sponsored noopener noreferrer" data-affiliate="true">B 현재가</a>'
            if active_b and is_allowed_affiliate_url(prod_b.get("affiliate_url"), allowed_aff)
            else '<span class="meta-line">대기</span>'
        )
        sticky_cta_html = f"""<aside class="sticky-cta-bar" aria-label="빠른 현재가 비교 바">
  <div class="sticky-cta-inner">
    <div class="sticky-slot">
      <div class="sticky-info">
        <div class="sticky-name">A · {esc(prod_a["type"])} ({esc(short_a)})</div>
        <div class="sticky-meta">3년 {esc(hero_tco_a)}</div>
      </div>
      {slot_a_btn}
    </div>
    <div class="sticky-slot">
      <div class="sticky-info">
        <div class="sticky-name">B · {esc(prod_b["type"])} ({esc(short_b)})</div>
        <div class="sticky-meta">3년 {esc(hero_tco_b)}</div>
      </div>
      {slot_b_btn}
    </div>
  </div>
</aside>"""

    body = f"""
<section class="compare-header-strip">
  <div class="breadcrumb"><a href="../index.html">홈</a> &rsaquo; {esc(cat_label)} 1:1 비교 &rsaquo; {esc(prod_a["type"])} vs {esc(prod_b["type"])}</div>
  <h1>{esc(prod_a["type"])}({esc(short_a)}) vs {esc(prod_b["type"])}({esc(short_b)})</h1>
  <p class="compare-takeaway">{esc(takeaway_line)}</p>
  <div class="badge-row">
    <span class="badge">카테고리: {esc(cat_label)}</span>
    <span class="badge">일 {comp["common_daily_hours"]:.0f}시간 · 연 {cat_cfg["active_months_per_year"]}개월 기준</span>
    <span class="badge">규칙 v{esc(rules["rule_version"])}</span>
    <span class="badge badge-green">확인일 {esc(prod_a["checked_date"])}</span>
  </div>
</section>

<!-- 1. Above-the-Fold VS 쇼케이스 (사진·배지·점수·가격·쿠팡 CTA 한눈에) -->
<section class="vs-showdown" aria-label="두 모델 핵심 비교 쇼케이스">
  <article class="product-hero-card{' is-winner' if a_is_winner else ''}">
    <div>
      <div class="card-ribbon-row">
        <span class="side-tag-a">MODEL A · {esc(prod_a["type"])}</span>
        {'<span class="winner-ribbon">' + esc(winner_badge_label) + '</span>' if a_is_winner else '<span class="challenger-ribbon">비교 모델</span>'}
      </div>
      {render_product_image(prod_a, config, frame_class="prod-photo-box", size_px=212)}
      <div class="prod-title-block">
        <h2>{esc(prod_a["name"])}</h2>
        <p class="prod-hook">{esc(prod_a.get("one_line_hook", prod_a["pros"][0]))}</p>
      </div>
      <div class="micro-specs" style="margin-top:10px;">
        <span class="micro-spec-chip">⚡ {prod_a["watt_w"]}W</span>
        <span class="micro-spec-chip">🔇 {prod_a["noise_db"]}dB</span>
        <span class="micro-spec-chip">필터 연 {fmt_krw(prod_a["annual_filter_krw"])}</span>
      </div>
    </div>
    <div>
      <div class="score-meter" style="margin-bottom:12px;">
        <div class="score-meter-top">
          <span class="score-label">온톨로지 종합점수</span>
          <span class="score-num" id="a-hero-score">{ma["ontology_score"]:.1f} / 100점</span>
        </div>
        <div class="score-track"><div class="score-fill-a" id="a-score-bar" style="width:{min(100, max(5, ma['ontology_score'])):.1f}%;"></div></div>
      </div>
      <div class="price-cta-box">
        {render_price_block(prod_a, fresh_a)}
        <div class="tco-mini-line">
          <span>3년 총비용(추정)</span>
          <strong id="a-hero-tco">{esc(hero_tco_a)}</strong>
        </div>
        {btn_a_hero}
      </div>
    </div>
  </article>

  <div class="vs-divider-col" aria-hidden="true">
    <div class="vs-emblem-lg">VS</div>
  </div>

  <article class="product-hero-card{' is-winner' if b_is_winner else ''}">
    <div>
      <div class="card-ribbon-row">
        <span class="side-tag-b">MODEL B · {esc(prod_b["type"])}</span>
        {'<span class="winner-ribbon">' + esc(winner_badge_label) + '</span>' if b_is_winner else '<span class="challenger-ribbon">비교 모델</span>'}
      </div>
      {render_product_image(prod_b, config, frame_class="prod-photo-box", size_px=212)}
      <div class="prod-title-block">
        <h2>{esc(prod_b["name"])}</h2>
        <p class="prod-hook">{esc(prod_b.get("one_line_hook", prod_b["pros"][0]))}</p>
      </div>
      <div class="micro-specs" style="margin-top:10px;">
        <span class="micro-spec-chip">⚡ {prod_b["watt_w"]}W</span>
        <span class="micro-spec-chip">🔇 {prod_b["noise_db"]}dB</span>
        <span class="micro-spec-chip">필터 연 {fmt_krw(prod_b["annual_filter_krw"])}</span>
      </div>
    </div>
    <div>
      <div class="score-meter" style="margin-bottom:12px;">
        <div class="score-meter-top">
          <span class="score-label">온톨로지 종합점수</span>
          <span class="score-num" id="b-hero-score">{mb["ontology_score"]:.1f} / 100점</span>
        </div>
        <div class="score-track"><div class="score-fill-b" id="b-score-bar" style="width:{min(100, max(5, mb['ontology_score'])):.1f}%;"></div></div>
      </div>
      <div class="price-cta-box">
        {render_price_block(prod_b, fresh_b)}
        <div class="tco-mini-line">
          <span>3년 총비용(추정)</span>
          <strong id="b-hero-tco">{esc(hero_tco_b)}</strong>
        </div>
        {btn_b_hero}
      </div>
    </div>
  </article>
</section>

<!-- 2. 3초 결론 — 이런 분은 A / 이런 분은 B -->
<div class="section-head">
  <div>
    <h2 class="section-title">3초 결론 · 나에게 맞는 모델 고르기</h2>
    <p class="section-sub">주거 환경·사용 시간·관리 성향에 따라 즉시 결정해 보세요.</p>
  </div>
</div>
<section class="grid-2" aria-label="상황별 페르소나 추천">
  <div class="persona-card">
    <h3>{esc(content["persona_a"]["heading"])}</h3>
    <div class="persona-highlight">{esc(content["persona_a"]["best_for"])}</div>
    <ul class="persona-list">{persona_a_pts}</ul>
    <div class="buy-check-pill"><strong>구매 전 체크:</strong> {esc(content["persona_a"]["buy_check"])}</div>
  </div>
  <div class="persona-card persona-b">
    <h3>{esc(content["persona_b"]["heading"])}</h3>
    <div class="persona-highlight">{esc(content["persona_b"]["best_for"])}</div>
    <ul class="persona-list">{persona_b_pts}</ul>
    <div class="buy-check-pill"><strong>구매 전 체크:</strong> {esc(content["persona_b"]["buy_check"])}</div>
  </div>
</section>

<!-- 3. 실시간 인터랙티브 3년 누적 비용 SVG 차트 + 슬라이더 계산기 -->
<section class="calc-panel" aria-label="실시간 3년 누적 비용 SVG 차트 및 계산기">
  <h2>우리 집 사용 패턴 실시간 3년 유지비 시뮬레이터</h2>
  <p class="meta-line">하루 사용시간·월 사용일수·누진 단가를 조절하면 아래 2개 차트와 3년 총비용·손익분기 시점이 즉시 바뀝니다.</p>

  <div class="control-grid">
    <div class="field">
      <label for="input-daily-hours">하루 사용시간 <span class="range-val" id="val-daily-hours">{int(comp["common_daily_hours"])}시간</span></label>
      <input type="range" id="input-daily-hours" min="1" max="24" step="1" value="{int(comp["common_daily_hours"])}">
      <span class="field-hint">1시간 ~ 24시간 조절</span>
    </div>
    <div class="field">
      <label for="input-days-month">월 사용일수 <span class="range-val" id="val-days-month">{elec_rules["default_days_per_month"]}일</span></label>
      <input type="range" id="input-days-month" min="1" max="31" step="1" value="{elec_rules["default_days_per_month"]}">
      <span class="field-hint">1일 ~ 31일 조절</span>
    </div>
    <div class="field">
      <label for="input-marginal-rate">주택용 전력 누진 단가</label>
      <select id="input-marginal-rate">
        <option value="120.0">1단계 (200kWh 이하 · 120.0원)</option>
        <option value="214.6" selected>2단계 (201~400kWh · 214.6원, 기본)</option>
        <option value="307.3">3단계 (400kWh 초과 · 307.3원)</option>
      </select>
      <span class="field-hint">기후·연료비 + 부가세 10% + 기금 3.7% 반영</span>
    </div>
  </div>

  <div class="kpi-grid">
    <div class="kpi-box">
      <div class="kpi-label">월 전기요금 격차</div>
      <div class="kpi-value" id="kpi-monthly-diff">{fmt_krw(comp["monthly_electricity_diff_krw"])}</div>
      <div class="kpi-sub">동일 가동시간 기준</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-label">3년 총비용 격차</div>
      <div class="kpi-value" id="kpi-3yr-diff">{diff_3yr_display}</div>
      <div class="kpi-sub">전기+필터+기기(유효 시)</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-label">초기 가격차 손익분기</div>
      <div class="kpi-value" id="kpi-breakeven">{esc(be_display)}</div>
      <div class="kpi-sub">연간 {cat_cfg["active_months_per_year"]}가동개월 기준</div>
    </div>
  </div>

  <div class="alert-box alert-green" id="breakeven-summary">{esc(comp["break_even_summary"])}</div>

  <div class="charts-grid">
    <div class="chart-card">
      <h3>① 1년차 → 2년차 → 3년차 누적 비용 추이</h3>
      <div class="svg-container" id="svg-cum-chart">{cum_svg}</div>
    </div>
    <div class="chart-card">
      <h3>② 기기값 vs 3년 전기요금 vs 3년 필터비 구성</h3>
      <div class="svg-container" id="svg-stack-chart">{stack_svg}</div>
    </div>
  </div>
</section>

<!-- 4. 한눈에 보는 스펙·비용 대조표 & 장단점 -->
<div class="section-head">
  <div>
    <h2 class="section-title">한눈에 보는 스펙 · 3년 TCO 상세 대조표</h2>
    <p class="section-sub">공개 한전 주택용(저압) 단가와 표준 소비전력 기준으로 산출한 상세 수치입니다.</p>
  </div>
</div>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th>비교 항목</th>
        <th>A · {esc(prod_a["type"])} ({esc(short_a)})</th>
        <th>B · {esc(prod_b["type"])} ({esc(short_b)})</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td>구동 방식</td>
        <td>{esc(prod_a["type"])}</td>
        <td>{esc(prod_b["type"])}</td>
      </tr>
      <tr>
        <td>정격 소비전력</td>
        <td><strong>{prod_a["watt_w"]}W</strong></td>
        <td><strong>{prod_b["watt_w"]}W</strong></td>
      </tr>
      <tr>
        <td>기준 소음 / 용량·면적</td>
        <td>{prod_a["noise_db"]}dB · {esc(prod_a["tank_or_area"])}</td>
        <td>{prod_b["noise_db"]}dB · {esc(prod_b["tank_or_area"])}</td>
      </tr>
      <tr>
        <td>기준 기기 가격 (24시간 검증)</td>
        <td>{render_price_block(prod_a, fresh_a, compact=True)}</td>
        <td>{render_price_block(prod_b, fresh_b, compact=True)}</td>
      </tr>
      <tr>
        <td>월 추정 전력량 (kWh)</td>
        <td id="a-monthly-kwh">{ma["monthly_kwh"]:.2f} kWh</td>
        <td id="b-monthly-kwh">{mb["monthly_kwh"]:.2f} kWh</td>
      </tr>
      <tr class="row-highlight">
        <td><strong>월 추정 전기요금</strong></td>
        <td id="a-monthly-elec"><strong>{fmt_krw(ma["monthly_electricity_krw"])}</strong></td>
        <td id="b-monthly-elec"><strong>{fmt_krw(mb["monthly_electricity_krw"])}</strong></td>
      </tr>
      <tr>
        <td>연간 필터·소모품비</td>
        <td>{fmt_krw(prod_a["annual_filter_krw"])}</td>
        <td>{fmt_krw(prod_b["annual_filter_krw"])}</td>
      </tr>
      <tr>
        <td>연간 총 유지비 (전기 {cat_cfg["active_months_per_year"]}개월+필터)</td>
        <td id="a-annual-run">{fmt_krw(ma["annual_running_krw"])}</td>
        <td id="b-annual-run">{fmt_krw(mb["annual_running_krw"])}</td>
      </tr>
      <tr>
        <td>3년 누적 유지비 (기기 제외)</td>
        <td id="a-run-3yr">{fmt_krw(ma["running_3yr_krw"])}</td>
        <td id="b-run-3yr">{fmt_krw(mb["running_3yr_krw"])}</td>
      </tr>
      <tr class="row-highlight">
        <td><strong>3년 총소유비용 (TCO)</strong></td>
        <td id="a-tco-3yr"><strong>{fmt_krw(ma["tco_3yr_krw"])}</strong></td>
        <td id="b-tco-3yr"><strong>{fmt_krw(mb["tco_3yr_krw"])}</strong></td>
      </tr>
      <tr>
        <td>온톨로지 가성비 점수 (100점 만점)</td>
        <td id="a-score"><strong>{ma["ontology_score"]:.1f}점</strong></td>
        <td id="b-score"><strong>{mb["ontology_score"]:.1f}점</strong></td>
      </tr>
      <tr>
        <td>제휴처 현재가 확인</td>
        <td>{btn_a_tbl}</td>
        <td>{btn_b_tbl}</td>
      </tr>
    </tbody>
  </table>
</div>

<div class="section-head">
  <div>
    <h2 class="section-title">실사용 핵심 분석 · 장단점 대조</h2>
    <p class="section-sub">전력 구조·소음·소모품 관점에서 두 모델의 트레이드오프를 정리했습니다.</p>
  </div>
</div>
<div class="card" style="margin-bottom:18px;">
  <p style="margin-top:0;"><strong>전력 소비 구조:</strong> {esc(content["power_insight"])}</p>
  <p><strong>소음 및 공간 적합성:</strong> {esc(content["noise_insight"])}</p>
  <p style="margin-bottom:0;"><strong>소모품 유지 구조:</strong> {esc(content["filter_insight"])}</p>
</div>

<div class="grid-2">
  <div class="card">
    <span class="side-tag-a">MODEL A</span>
    <h3 style="margin-top:8px;">{esc(prod_a["name"])}</h3>
    <div class="meta-line" style="font-weight:700;color:#059669;">장점</div>
    <ul class="pros-cons-list is-pros">{pros_a_html}</ul>
    <div class="meta-line" style="font-weight:700;color:#d97706;">유의점</div>
    <ul class="pros-cons-list is-cons">{cons_a_html}</ul>
  </div>
  <div class="card">
    <span class="side-tag-b">MODEL B</span>
    <h3 style="margin-top:8px;">{esc(prod_b["name"])}</h3>
    <div class="meta-line" style="font-weight:700;color:#059669;">장점</div>
    <ul class="pros-cons-list is-pros">{pros_b_html}</ul>
    <div class="meta-line" style="font-weight:700;color:#d97706;">유의점</div>
    <ul class="pros-cons-list is-cons">{cons_b_html}</ul>
  </div>
</div>

<!-- 5. 구매 전 꼭 확인할 3가지 체크리스트 -->
<div class="section-head">
  <div>
    <h2 class="section-title">구매 전 꼭 확인할 3가지 체크리스트</h2>
    <p class="section-sub">{esc(cat_label)} 결제 직전 놓치기 쉬운 실전 포인트입니다.</p>
  </div>
</div>
<section class="grid-3" aria-label="구매 전 체크리스트">
  {checklist_html}
</section>

<!-- 6. 자주 묻는 질문(FAQ) 아코디언 4종 -->
<div class="section-head">
  <div>
    <h2 class="section-title">자주 묻는 질문 (FAQ)</h2>
    <p class="section-sub">{esc(prod_a["type"])} 대 {esc(prod_b["type"])} 선택 시 가장 자주 확인하는 질문 4가지입니다.</p>
  </div>
</div>
<section class="faq-list" aria-label="자주 묻는 질문">
  {faq_html}
</section>

<section class="source-box">
  <strong>출처 · 규칙 기준 · 면책 안내</strong><br>
  · 전기요금 규칙 출처: <a href="{esc(elec_rules["source_url"])}" target="_blank" rel="noopener noreferrer">{esc(elec_rules["source_url"])}</a> (확인일: {esc(elec_rules["checked_date"])})<br>
  · 제품 사양 참고 출처: <a href="{esc(prod_a["source_url"])}" target="_blank" rel="noopener noreferrer">{esc(prod_a["source_url"])}</a> (확인일: {esc(prod_a["checked_date"])})<br>
  · 규칙 버전: {esc(rules["rule_version"])} (시행 기준일: {esc(rules["effective_date"])})<br>
  · {esc(elec_rules["disclaimer"])}<br>
  · {esc(rules["tco_and_score"]["disclaimer"])}
</section>

<script type="application/json" id="ontocalc-payload">{payload_json}</script>
"""
    title = f"{prod_a['type']}({short_a}) vs {prod_b['type']}({short_b}) 3년 전기요금·TCO 비교"
    desc = f"{prod_a['name']}과 {prod_b['name']}의 월 전기요금, 연간 유지비, 3년 총소유비용(TCO)과 손익분기 개월 수를 공개 규칙으로 비교합니다."
    page_html = render_layout(
        title=title,
        description=desc,
        body_html=body,
        config=config,
        rel_prefix="../",
        show_ftc_notice=has_active_affiliate,
        head_extra=faq_ld_script,
        sticky_cta_html=sticky_cta_html,
    )
    meta = {
        "slug": f"compare/{prod_a['id']}-vs-{prod_b['id']}.html",
        "category": prod_a["category"],
        "category_label": cat_label,
        "title": f"{prod_a['type']} vs {prod_b['type']}",
        "full_title": f"{prod_a['name']} vs {prod_b['name']}",
        "type_pair": f"{prod_a['type']} vs {prod_b['type']}",
        "prod_a": prod_a,
        "prod_b": prod_b,
        "fresh_a": fresh_a,
        "fresh_b": fresh_b,
        "monthly_elec_diff_krw": comp["monthly_electricity_diff_krw"],
        "running_3yr_diff_krw": comp["running_3yr_diff_krw"],
        "tco_3yr_diff_krw": comp["tco_3yr_diff_krw"],
        "break_even_display": be_display,
        "verdict_line": takeaway_line,
        "has_active_affiliate": has_active_affiliate,
    }
    return page_html, meta


def render_jeonse_wolse_page(config: dict[str, Any], rules: dict[str, Any]) -> str:
    """프리미엄 토스풍 전월세 전환·법정 상한 게이지 실시간 계산기 페이지 생성."""
    jw = rules["jeonse_wolse"]
    sample = calculate_jeonse_to_wolse(
        jeonse_deposit_krw=300_000_000,
        target_deposit_krw=100_000_000,
        base_rate_percent=jw["default_base_rate_percent"],
        rules=rules,
    )
    jw_payload = json.dumps(jw, ensure_ascii=False).replace("</", "<\\/")

    body = f"""
<section class="hero-dark" style="padding:32px 30px 28px;">
  <div class="breadcrumb" style="color:#94a3b8;"><a href="../index.html" style="color:#94a3b8;">홈</a> &rsaquo; 주거 금융 규칙 계산기</div>
  <div class="hero-eyebrow">주택임대차보호법 제7조의2 법정 상한 검증</div>
  <h1 style="font-size:1.78rem;">전월세 전환율 · 월세 부담 <em>실시간 계산기</em></h1>
  <p class="hero-sub">임대인이 제시한 반전세·월세 전환율이 법정 상한(연 {jw["legal_cap_percent"]:.1f}%와 한국은행 기준금리 + {jw["legal_addon_percent"]:.1f}%p 중 낮은 비율)을 넘는지 3초 만에 점검하세요.</p>
  <div class="badge-row" style="margin-top:0;">
    <span class="badge" style="background:rgba(255,255,255,0.1);border-color:rgba(255,255,255,0.2);color:#e2e8f0;">규칙 v{esc(rules["rule_version"])}</span>
    <span class="badge" style="background:rgba(16,185,129,0.2);border-color:rgba(110,231,183,0.35);color:#6ee7b7;">법령 확인일 {esc(jw["checked_date"])}</span>
    <span class="badge" style="background:rgba(255,255,255,0.1);border-color:rgba(255,255,255,0.2);color:#e2e8f0;">서버 전송 0건 · 브라우저 즉시 연산</span>
  </div>
</section>

<section class="calc-panel" aria-label="전세에서 월세 전환 계산기">
  <h2>1. 전세 → 반전세·월세 전환 계산</h2>
  <p class="meta-line">금액을 입력하면 아래 추정 월세와 법정 상한 초과 여부가 실시간으로 계산됩니다.</p>

  <div class="control-grid">
    <div class="field">
      <label for="jw-jeonse">기존 전세 보증금 (만원)</label>
      <input type="number" id="jw-jeonse" min="0" step="100" value="30000">
      <span class="field-hint">예: 30000 = 3억 원</span>
    </div>
    <div class="field">
      <label for="jw-deposit">전환 후 보증금 (만원)</label>
      <input type="number" id="jw-deposit" min="0" step="100" value="10000">
      <span class="field-hint">예: 10000 = 1억 원</span>
    </div>
    <div class="field">
      <label for="jw-base-rate">한국은행 기준금리 (%)</label>
      <input type="number" id="jw-base-rate" min="0" max="15" step="0.25" value="{jw["default_base_rate_percent"]}">
      <span class="field-hint">법정 가산율 +{jw["legal_addon_percent"]:.1f}%p 자동 반영</span>
    </div>
    <div class="field">
      <label for="jw-custom-rate">임대인 제시 전환율 (%)</label>
      <input type="number" id="jw-custom-rate" min="0.1" max="20" step="0.1" placeholder="비워두면 법정 상한 자동 적용">
      <span class="field-hint">법정 상한 초과 여부 자동 경고</span>
    </div>
    <div class="field">
      <label for="contract-date">계약 기준일 (YYYY-MM-DD)</label>
      <input type="date" id="contract-date" min="1900-01-01" max="2099-12-31" value="{esc(rules["effective_date"])}">
      <span class="field-warning" id="contract-date-msg" role="alert"></span>
    </div>
  </div>

  <!-- 토스풍 대형 결과 숫자 + 법정 상한 게이지 바 -->
  <div class="toss-result-hero">
    <div>
      <div class="toss-big-label">매월 추정 월세</div>
      <div class="toss-big-num" id="jw-out-monthly">{fmt_krw(sample["monthly_rent_krw"])}</div>
      <div class="toss-sub-row">
        <span>연간 누적 <strong id="jw-out-annual">{fmt_krw(sample["annual_rent_krw"])}</strong></span>
        <span>2년(24개월) 누적 <strong id="jw-out-2yr">{fmt_krw(sample["two_year_rent_krw"])}</strong></span>
      </div>
    </div>
    <div class="gauge-box">
      <div class="gauge-head">
        <span>전환율 법정 상한 게이지</span>
        <span class="badge badge-green" id="jw-gauge-badge">법정 상한 이내</span>
      </div>
      <div class="meta-line">법정 상한 <strong id="jw-out-legal-rate">{sample["legal_max_rate_percent"]:.2f}%</strong> · 현재 적용 <strong id="jw-out-applied-rate">{sample["applied_rate_percent"]:.2f}%</strong></div>
      <div class="gauge-track" aria-label="법정 상한 대비 적용 전환율 게이지">
        <div class="gauge-fill" id="jw-gauge-fill" style="width:50%;"></div>
        <div class="gauge-cap-marker" id="jw-gauge-cap" style="left:50%;" title="법정 전환율 상한선"></div>
      </div>
      <div class="gauge-scale">
        <span>0%</span>
        <span>법정 상한선 (검은 눈금)</span>
        <span>10%+</span>
      </div>
    </div>
  </div>

  <div id="jw-cap-alert" class="alert-box alert-green">적용 전환율({sample["applied_rate_percent"]:.2f}%)이 법정 상한({sample["legal_max_rate_percent"]:.2f}%) 범위 이내입니다.</div>
</section>

<section class="calc-panel" aria-label="월세에서 전세 환산 계산기">
  <h2>2. 월세 → 전세 보증금 역산</h2>
  <p class="meta-line">현재 월세를 전세 보증금으로 환산해 전세대출 이자와 직접 비교해 보세요.</p>
  <div class="control-grid">
    <div class="field">
      <label for="rev-deposit">현재 보증금 (만원)</label>
      <input type="number" id="rev-deposit" min="0" step="100" value="5000">
    </div>
    <div class="field">
      <label for="rev-rent">현재 월세 (만원)</label>
      <input type="number" id="rev-rent" min="0" step="5" value="80">
    </div>
    <div class="field">
      <label for="rev-rate">적용 전환율 (%)</label>
      <input type="number" id="rev-rate" min="0.1" max="20" step="0.1" value="5.0">
    </div>
  </div>
  <div class="kpi-grid">
    <div class="kpi-box">
      <div class="kpi-label">월세 환산 보증금</div>
      <div class="kpi-value" id="rev-out-converted">192,000,000원</div>
      <div class="kpi-sub">월세 × 12 ÷ 전환율</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-label">총 전세 환산액</div>
      <div class="kpi-value" id="rev-out-jeonse">242,000,000원</div>
      <div class="kpi-sub">현재 보증금 + 환산 보증금</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-label">의사결정 가이드</div>
      <div class="kpi-value" style="font-size:1.05rem;">전세대출 금리와 대조</div>
      <div class="kpi-sub">전환율 &gt; 대출금리면 전세가 유리한 경향</div>
    </div>
  </div>
</section>

<section class="card" aria-label="맞춤 비교 리포트 PDF 대기 신청">
  <h2>3. ₩2,900 맞춤 전월세·대출 비교 리포트 PDF (출시 대기 알림)</h2>
  <p class="meta-line">후보 매물 3곳의 보증금·월세·전세대출 이자·관리비를 1장 PDF 비교표로 정리하는 소액 리포트(₩2,900 예정)를 준비 중입니다. 수요 검증을 위해 관심 항목을 남겨 두실 수 있습니다(현재 베타 단계로 외부 서버 전송 없음).</p>
  <form id="pdf-waitlist-form" class="control-grid">
    <div class="field">
      <label for="waitlist-note">관심 비교 항목 메모</label>
      <input type="text" id="waitlist-note" placeholder="예: 2년 반전세 vs 버팀목 대출 비교">
    </div>
    <div class="field" style="justify-content:flex-end;background:transparent;border:none;padding:0;">
      <button type="submit" class="btn">출시 대기 관심 등록</button>
    </div>
  </form>
  <div id="pdf-waitlist-result" class="meta-line" style="margin-top:10px;"></div>
</section>

<section class="source-box">
  <strong>출처 · 법령 기준 · 면책 안내</strong><br>
  · 법령 출처: <a href="{esc(jw["source_url"])}" target="_blank" rel="noopener noreferrer">{esc(jw["source_url"])}</a> (확인일: {esc(jw["checked_date"])})<br>
  · {esc(jw["disclaimer"])}
</section>

<script type="application/json" id="jw-payload">{jw_payload}</script>
"""
    return render_layout(
        title="전월세 전환율·월세 부담 실시간 계산기",
        description="주택임대차보호법 법정 전환율 상한을 기준으로 전세→월세 및 월세→전세 환산액을 즉시 계산합니다.",
        body_html=body,
        config=config,
        rel_prefix="../",
        show_ftc_notice=False,
    )


def render_index_page(
    compare_metas: list[dict[str, Any]],
    config: dict[str, Any],
    rules: dict[str, Any],
) -> str:
    """노써치·토스급 프리미엄 메인 허브 index.html 생성."""
    cat_counts: dict[str, int] = {}
    for item in compare_metas:
        cat_counts[item["category"]] = cat_counts.get(item["category"], 0) + 1

    cards_html = []
    for item in compare_metas:
        pa = item["prod_a"]
        pb = item["prod_b"]
        short_a = extract_short_model(pa)
        short_b = extract_short_model(pb)
        diff_badge = f"3년 유지비 약 {fmt_manwon(item['running_3yr_diff_krw'])} 차이"
        if item["tco_3yr_diff_krw"] is not None:
            diff_badge = f"3년 총비용 약 {fmt_manwon(item['tco_3yr_diff_krw'])} 차이"

        cards_html.append(
            f"""<article class="matchup-card" data-card-category="{esc(item["category"])}">
  <div>
    <div class="matchup-top">
      <span class="badge badge-blue">{esc(item["category_label"])}</span>
      <span class="diff-pill">💰 {esc(diff_badge)}</span>
    </div>

    <div class="matchup-stage" style="margin:12px 0;">
      <div class="matchup-side">
        {render_product_image(pa, config, frame_class="hub-photo-box", size_px=112)}
        <div class="matchup-side-type">{esc(pa["type"])}</div>
        <div class="matchup-side-model">{esc(short_a)}</div>
        <span class="matchup-side-spec">{pa["watt_w"]}W · {pa["noise_db"]}dB</span>
      </div>
      <div class="vs-emblem" aria-hidden="true">VS</div>
      <div class="matchup-side">
        {render_product_image(pb, config, frame_class="hub-photo-box", size_px=112)}
        <div class="matchup-side-type">{esc(pb["type"])}</div>
        <div class="matchup-side-model">{esc(short_b)}</div>
        <span class="matchup-side-spec">{pb["watt_w"]}W · {pb["noise_db"]}dB</span>
      </div>
    </div>

    <h3 class="matchup-title">{esc(item["title"])}</h3>
    <div class="meta-line" style="margin:4px 0 10px;">월 전기요금 격차 약 {item["monthly_elec_diff_krw"]:,}원 · 손익분기 {esc(item["break_even_display"])}</div>
    <div class="matchup-verdict">{esc(item["verdict_line"])}</div>
  </div>
  <div>
    <a class="btn-matchup" href="{esc(item["slug"])}">비교 결과 &amp; 계산기 보기 →</a>
  </div>
</article>"""
        )

    # 에디토리얼 인포그래픽용 인라인 SVG 3종 (외부 CDN 0건)
    svg_prog = """<svg viewBox="0 0 280 110" role="img" aria-label="한전 주택용 전력 누진 1~3단계 상승 그래프" style="width:100%;height:auto;display:block;">
  <rect x="24" y="64" width="52" height="32" rx="6" fill="#93c5fd"/>
  <text x="50" y="58" text-anchor="middle" font-size="11" font-weight="800" fill="#1e40af">120원</text>
  <text x="50" y="106" text-anchor="middle" font-size="10.5" fill="#64748b">1단계</text>
  <rect x="114" y="40" width="52" height="56" rx="6" fill="#2563eb"/>
  <text x="140" y="34" text-anchor="middle" font-size="11" font-weight="800" fill="#1d4ed8">214.6원</text>
  <text x="140" y="106" text-anchor="middle" font-size="10.5" fill="#64748b">2단계</text>
  <rect x="204" y="16" width="52" height="80" rx="6" fill="#ea580c"/>
  <text x="230" y="11" text-anchor="middle" font-size="11" font-weight="800" fill="#c2410c">307.3원</text>
  <text x="230" y="106" text-anchor="middle" font-size="10.5" fill="#64748b">3단계</text>
</svg>"""

    svg_filter = """<svg viewBox="0 0 280 110" role="img" aria-label="연간 필터 및 소모품비 3년 누적 그래프" style="width:100%;height:auto;display:block;">
  <rect x="20" y="24" width="110" height="22" rx="5" fill="#1e293b"/>
  <text x="75" y="39" text-anchor="middle" font-size="10.5" font-weight="700" fill="#ffffff">기기값</text>
  <rect x="134" y="24" width="126" height="22" rx="5" fill="#f59e0b"/>
  <text x="197" y="39" text-anchor="middle" font-size="10.5" font-weight="800" fill="#ffffff">3년 필터 + 소모품</text>
  <rect x="20" y="62" width="140" height="22" rx="5" fill="#1e293b"/>
  <text x="90" y="77" text-anchor="middle" font-size="10.5" font-weight="700" fill="#ffffff">필터 없는 구조</text>
  <rect x="164" y="62" width="38" height="22" rx="5" fill="#10b981"/>
  <text x="183" y="77" text-anchor="middle" font-size="10.5" font-weight="800" fill="#ffffff">0원</text>
</svg>"""

    svg_breakeven = """<svg viewBox="0 0 280 110" role="img" aria-label="기기값과 유지비 역전 시점 손익분기 교차 그래프" style="width:100%;height:auto;display:block;">
  <line x1="22" y1="92" x2="262" y2="92" stroke="#cbd5e1" stroke-width="1.5"/>
  <polyline points="28,76 112,56 196,36 254,18" fill="none" stroke="#ea580c" stroke-width="3" stroke-linecap="round"/>
  <polyline points="28,54 112,50 196,46 254,42" fill="none" stroke="#2563eb" stroke-width="3" stroke-linecap="round"/>
  <circle cx="140" cy="49" r="5.5" fill="#059669" stroke="#ffffff" stroke-width="2"/>
  <text x="140" y="34" text-anchor="middle" font-size="10.5" font-weight="800" fill="#047857">손익분기 역전!</text>
  <text x="34" y="105" font-size="10" fill="#64748b">구매 직후</text>
  <text x="220" y="105" font-size="10" fill="#64748b">3년 누적</text>
</svg>"""

    body = f"""
<section class="hero-dark">
  <div class="hero-eyebrow">가전 3년 진짜 유지비 · 공개 규칙 비교 미디어</div>
  <h1>기기값만 보고 샀다가 <em>전기세·필터비 폭탄?</em><br>3년 진짜 유지비를 10초 만에 비교하세요</h1>
  <p class="hero-sub">한전 주택용 전력 누진 단가와 연간 소모품비를 공개 공식으로 합산해 기기값 + 3년 유지비(TCO)와 손익분기 역전 시점을 숫자로 보여드립니다.</p>
  <div class="hero-actions">
    <a class="btn-hero-primary" href="#vs-hub">인기 VS 매치업 {len(compare_metas)}종 보기 ↓</a>
    <a class="btn-hero-ghost" href="calc/jeonse-wolse.html">전월세 전환율 계산기 →</a>
  </div>
  <div class="trust-strip">
    <div class="trust-card">
      <div class="trust-card-top">
        <span class="trust-card-title">공개 한전 누진 규칙</span>
        <span class="trust-pill">v{esc(rules["rule_version"])}</span>
      </div>
      <p>주택용 저압 1~3단계 단가 + 기후·연료비·부가세 10%·기금 3.7%까지 투명 반영</p>
    </div>
    <div class="trust-card">
      <div class="trust-card-top">
        <span class="trust-card-title">3년 TCO 자동 연산</span>
        <span class="trust-pill">비교 {len(compare_metas)}종</span>
      </div>
      <p>초기 기기값 + 3년 전기요금 + 3년 필터비를 실시간 슬라이더·SVG 차트로 비교</p>
    </div>
    <div class="trust-card">
      <div class="trust-card-top">
        <span class="trust-card-title">매일 04:00 자동 검증</span>
        <span class="trust-pill">24h 신선도</span>
      </div>
      <p>확인 {config["price_max_age_hours"]}시간 초과 가격 자동 숨김 · 외부 광고/추적 스크립트 0건</p>
    </div>
  </div>
</section>

<!-- 인기 VS 매치업 허브 -->
<div class="section-head" id="vs-hub">
  <div>
    <h2 class="section-title">가전 1:1 VS 매치업 · 3년 유지비 비교</h2>
    <p class="section-sub">실제 제품 사진과 3년 비용 격차를 한눈에 보고 원하는 매치업을 눌러 시뮬레이션하세요.</p>
  </div>
</div>

<div class="filter-bar" role="group" aria-label="카테고리 필터">
  <button type="button" class="filter-btn active" data-filter-category="all">전체 ({len(compare_metas)})</button>
  <button type="button" class="filter-btn" data-filter-category="humidifier">가습기 ({cat_counts.get("humidifier", 0)})</button>
  <button type="button" class="filter-btn" data-filter-category="air_purifier">공기청정기 ({cat_counts.get("air_purifier", 0)})</button>
  <button type="button" class="filter-btn" data-filter-category="heater">저전력 전기히터 ({cat_counts.get("heater", 0)})</button>
</div>

<section class="grid-2" aria-label="1:1 VS 매치업 비교 목록">
  {"".join(cards_html)}
</section>

<!-- 에디토리얼 인포그래픽 섹션 -->
<section class="editorial-section" aria-label="가전 숨은 비용 인포그래픽">
  <div class="section-head" style="margin-top:0;">
    <div>
      <h2 class="section-title">가전 살 때 80%가 놓치는 3가지 숨은 비용</h2>
      <p class="section-sub">할인가 숫자만 보고 결제하기 전에 꼭 확인해야 할 3년 TCO 구조입니다.</p>
    </div>
  </div>
  <div class="grid-3">
    <article class="editorial-card">
      <div class="editorial-svg-wrap">{svg_prog}</div>
      <h3>① 전기요금 누진의 함정</h3>
      <p>가정 전력 사용량이 400kWh를 넘으면 kWh당 단가가 1단계(120원) 대비 2.5배 이상(307.3원) 뜁니다. 가열식 가습기·온풍기 같은 고출력 가전은 누진 구간을 반드시 시뮬레이션해야 합니다.</p>
    </article>
    <article class="editorial-card">
      <div class="editorial-svg-wrap">{svg_filter}</div>
      <h3>② 매년 쌓이는 필터·소모품비</h3>
      <p>기기값이 저렴해도 연 4~8만원대 기화·HEPA 필터를 3년 교체하면 기기값에 맞먹는 소모품비가 누적됩니다. OntoCalc는 3년 필터비를 스택 바로 투명하게 분리해 보여줍니다.</p>
    </article>
    <article class="editorial-card">
      <div class="editorial-svg-wrap">{svg_breakeven}</div>
      <h3>③ 기기값 + 유지비 역전 시점</h3>
      <p>초기 구매가가 몇 만원 더 비싼 저전력 모델이라도 월 전기요금 절감으로 몇 가동개월 만에 차액을 회수하고, 이후 3년 누적 비용을 크게 줄여줍니다.</p>
    </article>
  </div>
</section>

<!-- 전월세 계산기 스포트라이트 -->
<section class="jw-spotlight" aria-label="전월세 전환율 계산기 안내">
  <div>
    <span class="badge badge-green">주거 금융 규칙 계산기</span>
    <h2>반전세·월세 전환율, 법정 상한 초과 여부 3초 점검</h2>
    <p>주택임대차보호법 기준(연 10%와 한국은행 기준금리 + 2.0%p 중 낮은 비율)으로 적정 월세와 상한 초과 금액을 토스풍 게이지로 즉시 확인하세요.</p>
  </div>
  <a class="btn" href="calc/jeonse-wolse.html">전월세 전환 계산기 열기 →</a>
</section>

<section class="source-box">
  <strong>운영 투명성 및 데이터 신선도 안내</strong><br>
  · 모든 수치는 한국전력공사 주택용 전력(저압) 단가와 공개 법령 기준을 바탕으로 결정론적 규칙으로 산출됩니다.<br>
  · 가격 정보는 확인 시각 기준 {config["price_max_age_hours"]}시간이 경과하면 자동으로 숨김 처리됩니다.<br>
  · 기준 확인일: {esc(rules["effective_date"])} · 규칙 버전: {esc(rules["rule_version"])}
</section>
"""
    return render_layout(
        title="가전 3년 진짜 유지비(TCO) · 전월세 전환 비교 계산기",
        description=config["site_tagline"],
        body_html=body,
        config=config,
        rel_prefix="",
        show_ftc_notice=bool(config.get("monetization_enabled", False)),
    )


def render_trust_pages(config: dict[str, Any], rules: dict[str, Any]) -> dict[str, str]:
    """필수 신뢰 페이지 5종(about, privacy, terms, disclaimer, contact) 생성."""
    eff = esc(rules["effective_date"])
    ver = esc(rules["rule_version"])
    elec_src = esc(rules["electricity_residential_low_voltage"]["source_url"])
    jw_src = esc(rules["jeonse_wolse"]["source_url"])

    pages: dict[str, tuple[str, str, str]] = {
        "about.html": (
            "서비스 소개 및 계산 규칙",
            "OntoCalc & Check의 규칙 기반 계산 방식과 데이터 검증 원칙을 안내합니다.",
            f"""
<section class="hero">
  <h1>서비스 소개 및 계산 규칙</h1>
  <p>{esc(config["site_name"])}는 소비자가 가전제품 유지비와 주거 전환 비용을 과장된 광고 문구 없이 숫자로 비교할 수 있도록 만든 정적 계산기입니다.</p>
</section>
<section class="card">
  <h2>핵심 설계 원칙</h2>
  <ul>
    <li><strong>결정론적 공식 공개</strong>: 전기요금은 한국전력공사 주택용 저압 단가({elec_src})에 기후환경요금·연료비조정요금·부가세 10%·전력산업기반기금 3.7%를 동일하게 반영합니다.</li>
    <li><strong>24시간 가격 신선도 통제</strong>: 가격 확인 시각이 {config["price_max_age_hours"]}시간을 초과한 항목은 부정확한 정보 노출을 막기 위해 자동으로 숨김 처리합니다.</li>
    <li><strong>법정 전환율 상한 검증</strong>: 전월세 계산기는 주택임대차보호법 기준({jw_src})을 따릅니다.</li>
    <li><strong>외부 추적 스크립트 비사용</strong>: 모든 계산은 사용자 브라우저 내부에서 오프라인으로 즉시 실행됩니다.</li>
  </ul>
  <p class="meta-line">규칙 버전: {ver} · 최종 확인일: {eff}</p>
</section>
""",
        ),
        "privacy.html": (
            "개인정보처리방침",
            "OntoCalc & Check의 개인정보 최소 수집 및 로컬 연산 원칙을 안내합니다.",
            f"""
<section class="hero">
  <h1>개인정보처리방침</h1>
  <p>시행일: {eff}</p>
</section>
<section class="card">
  <h2>1. 개인정보 수집 최소화 원칙</h2>
  <p>{esc(config["operator_name"])}는 정적 웹사이트 구조로 운영되며, 계산기에 입력하는 사용시간·보증금·월세·날짜 값은 사용자의 브라우저 내에서만 처리되고 외부 서버로 전송하거나 저장하지 않습니다.</p>
  <h2>2. 쿠키 및 제3자 추적 도구</h2>
  <p>본 사이트는 별도의 광고 추적 스크립트나 행동 분석 쿠키를 삽입하지 않습니다. 제휴 링크를 클릭해 외부 쇼핑몰로 이동한 이후의 정보 처리는 해당 외부 사이트의 개인정보처리방침을 따릅니다.</p>
  <h2>3. 문의처</h2>
  <p>개인정보 보호 관련 문의는 <a href="contact.html">문의 페이지</a>의 공식 이메일({esc(config["contact_email"])})로 연락하실 수 있습니다.</p>
</section>
""",
        ),
        "terms.html": (
            "이용약관",
            "OntoCalc & Check 이용 조건 및 책임 한계를 안내합니다.",
            f"""
<section class="hero">
  <h1>이용약관</h1>
  <p>시행일: {eff}</p>
</section>
<section class="card">
  <h2>1. 목적</h2>
  <p>본 약관은 {esc(config["site_name"])}가 제공하는 가전 3년 유지비 비교 및 전월세 전환 계산 도구의 이용 조건을 규정합니다.</p>
  <h2>2. 정보의 성격</h2>
  <p>본 사이트의 모든 계산 결과는 공개된 단가·법령 및 표준 스펙을 기반으로 산출한 참고 자료입니다. 실제 구매 가격, 전기요금 청구액, 임대차 계약 조건은 개별 상황에 따라 달라질 수 있으므로 최종 의사결정 전 공식 기관 및 판매처에서 직접 확인해야 합니다.</p>
  <h2>3. 서비스 변경 및 중단</h2>
  <p>운영팀은 계산 규칙 갱신, 법령 개정 또는 정책 준수를 위해 콘텐츠나 제휴 기능을 사전 예고 없이 수정하거나 일시 중단할 수 있습니다.</p>
</section>
""",
        ),
        "disclaimer.html": (
            "면책 고지 및 제휴 투명성 안내",
            "계산 오차 가능성, 제휴 수수료 고지 및 표시광고법 준수 정책을 안내합니다.",
            f"""
<section class="hero">
  <h1>면책 고지 및 제휴 투명성 안내</h1>
  <p>기준일: {eff}</p>
</section>
<section class="card">
  <h2>1. 계산 결과 면책</h2>
  <p>전기요금 추정치 및 3년 총소유비용(TCO)은 표준 가동 조건을 가정한 시뮬레이션 결과이며, 가구별 누적 사용량·계절·요금제 변경에 따라 실제 고지서 금액과 차이가 발생할 수 있습니다. 특정 제품의 효능이나 가격 우위를 단정하지 않습니다.</p>
  <h2>2. 제휴 마케팅 고지</h2>
  <p>제휴 기능이 활성화된 페이지에 외부 제휴 링크가 포함된 경우, 페이지 최상단에 경제적 이해관계 문구를 명시하고 링크에 <code>rel="sponsored"</code> 속성을 부여합니다. 제휴 링크가 미설정된 항목은 비활성 버튼으로 표시됩니다.</p>
  <h2>3. 데이터 출처</h2>
  <p>전기요금 기준: <a href="{elec_src}" target="_blank" rel="noopener noreferrer">{elec_src}</a><br>
  전월세 전환율 기준: <a href="{jw_src}" target="_blank" rel="noopener noreferrer">{jw_src}</a></p>
</section>
""",
        ),
        "contact.html": (
            "문의 및 오류 제보",
            "계산 규칙 오류 제보 및 운영 문의 방법을 안내합니다.",
            f"""
<section class="hero">
  <h1>문의 및 오류 제보</h1>
  <p>계산 공식 개선 제안, 단가 변경 제보, 제휴 표기 관련 문의는 아래 공식 채널로 접수해 주세요.</p>
</section>
<section class="card">
  <h2>공식 연락처</h2>
  <ul>
    <li>운영 주체: {esc(config["operator_name"])}</li>
    <li>공식 이메일: <strong>{esc(config["contact_email"])}</strong></li>
    <li>규칙 버전: {ver} (확인일: {eff})</li>
  </ul>
  <p class="meta-line">제보 시 해당 페이지 주소와 확인된 공식 출처 URL을 함께 남겨 주시면 검토 후 다음 자동 빌드에 반영합니다.</p>
</section>
""",
        ),
    }

    rendered: dict[str, str] = {}
    for filename, (title, desc, body) in pages.items():
        rendered[filename] = render_layout(
            title=title,
            description=desc,
            body_html=body,
            config=config,
            rel_prefix="",
            show_ftc_notice=False,
        )
    return rendered


def build_site(
    data_dir: Path,
    dist_dir: Path,
    now_dt: datetime | None = None,
    respect_daily_cap: bool = False,
) -> dict[str, Any]:
    """전체 정적 사이트 빌드 실행 및 manifest dict 반환."""
    ref_now = now_dt if now_dt is not None else datetime.now(KST)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=KST)

    config = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
    rules = json.loads((data_dir / "rules.json").read_text(encoding="utf-8"))
    products = json.loads((data_dir / "products.json").read_text(encoding="utf-8"))

    # 기존 manifest 로드(일일 신규 발행 상한 모드 지원)
    prev_pages: set[str] = set()
    manifest_path = dist_dir / "build-manifest.json"
    if respect_daily_cap and manifest_path.exists():
        prev_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        prev_pages = set(prev_manifest.get("compare_pages", []))

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    (dist_dir / "assets").mkdir(parents=True, exist_ok=True)
    (dist_dir / "compare").mkdir(parents=True, exist_ok=True)
    (dist_dir / "calc").mkdir(parents=True, exist_ok=True)

    # GitHub Pages 정적 배포용 .nojekyll 자동 생성
    (dist_dir / ".nojekyll").write_text("", encoding="utf-8")

    # 정적 자산 기록
    (dist_dir / "assets" / "style.css").write_text(build_css(), encoding="utf-8")
    (dist_dir / "assets" / "calc.js").write_text(build_js(), encoding="utf-8")

    # 블로그·SNS 대표 비교 차트 PNG 영구 호스팅 복사
    cards_src = ROOT_DIR / "seed-posts" / "images"
    if cards_src.exists():
        cards_dst = dist_dir / "assets" / "cards"
        cards_dst.mkdir(parents=True, exist_ok=True)
        for img_path in sorted(cards_src.glob("card_*.png")):
            shutil.copy2(img_path, cards_dst / img_path.name)

    # 동일 카테고리 1:1 조합 생성
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for p in products:
        by_cat.setdefault(p["category"], []).append(p)

    compare_metas: list[dict[str, Any]] = []
    new_pages_today = 0
    max_daily_new = int(config.get("max_daily_new_pages", 3))

    for category, items in by_cat.items():
        for prod_a, prod_b in combinations(items, 2):
            slug = f"compare/{prod_a['id']}-vs-{prod_b['id']}.html"
            if respect_daily_cap and prev_pages and slug not in prev_pages:
                if new_pages_today >= max_daily_new:
                    continue
                new_pages_today += 1

            page_html, meta = render_compare_page(prod_a, prod_b, config, rules, now_dt=ref_now)
            (dist_dir / slug).write_text(page_html, encoding="utf-8")
            compare_metas.append(meta)

    # 전월세 계산기
    jw_html = render_jeonse_wolse_page(config, rules)
    (dist_dir / "calc" / "jeonse-wolse.html").write_text(jw_html, encoding="utf-8")

    # 필수 신뢰 페이지 5종
    trust_pages = render_trust_pages(config, rules)
    for fname, content in trust_pages.items():
        (dist_dir / fname).write_text(content, encoding="utf-8")

    # 메인 허브
    index_html = render_index_page(compare_metas, config, rules)
    (dist_dir / "index.html").write_text(index_html, encoding="utf-8")

    # 전체 페이지 목록 수집
    all_pages = (
        ["index.html", "calc/jeonse-wolse.html"]
        + sorted(trust_pages.keys())
        + [m["slug"] for m in compare_metas]
    )

    # sitemap.xml & robots.txt
    base_url = config["base_url"].rstrip("/")
    lastmod = ref_now.astimezone(KST).strftime("%Y-%m-%d")
    url_entries = "\n".join(
        f"  <url>\n    <loc>{esc(base_url)}/{esc(p)}</loc>\n    <lastmod>{lastmod}</lastmod>\n  </url>"
        for p in all_pages
    )
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{url_entries}\n"
        "</urlset>\n"
    )
    (dist_dir / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    robots_txt = f"User-agent: *\nAllow: /\nSitemap: {base_url}/sitemap.xml\n"
    (dist_dir / "robots.txt").write_text(robots_txt, encoding="utf-8")

    manifest = {
        "site_name": config["site_name"],
        "base_url": base_url,
        "built_at": ref_now.astimezone(KST).isoformat(timespec="seconds"),
        "rule_version": rules["rule_version"],
        "effective_date": rules["effective_date"],
        "monetization_enabled": bool(config.get("monetization_enabled", False)),
        "max_daily_new_pages": max_daily_new,
        "total_pages": len(all_pages),
        "compare_page_count": len(compare_metas),
        "compare_pages": [m["slug"] for m in compare_metas],
        "pages": all_pages,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="OntoCalc & Check 정적 사이트 빌더")
    parser.add_argument("--data-dir", type=Path, default=ROOT_DIR / "data")
    parser.add_argument("--dist-dir", type=Path, default=ROOT_DIR / "dist")
    parser.add_argument("--now", type=str, default=None, help="기준 시각(ISO-8601)")
    parser.add_argument("--respect-daily-cap", action="store_true", help="일일 신규 페이지 상한 적용")
    args = parser.parse_args()

    now_dt = parse_iso_datetime(args.now) if args.now else None
    manifest = build_site(
        data_dir=args.data_dir,
        dist_dir=args.dist_dir,
        now_dt=now_dt,
        respect_daily_cap=args.respect_daily_cap,
    )
    print(
        f"[BUILD OK] pages={manifest['total_pages']} "
        f"(compare={manifest['compare_page_count']}) "
        f"rule={manifest['rule_version']} dist={args.dist_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
