"""OntoCalc & Check 정적 사이트 빌더 (Python 표준 라이브러리 전용, 외부 CDN 0건).

data/config.json, data/rules.json, data/products.json 을 읽어
dist/ 에 완전 오프라인·반응형 한국어 정적 웹사이트와 SEO 메타 파일을 생성한다.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import html
from itertools import combinations
import json
from pathlib import Path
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


def is_allowed_affiliate_url(url: str | None, allowed_domains: list[str]) -> bool:
    """허용된 제휴 도메인(HTTPS) 여부 검증."""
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


def format_checked_kst(iso_str: str) -> str:
    """ISO 타임스탬프를 YYYY-MM-DD HH:MM (KST) 형식으로 변환."""
    dt = parse_iso_datetime(iso_str).astimezone(KST)
    return dt.strftime("%Y-%m-%d %H:%M (KST)")


def generate_pair_analysis(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    comp: dict[str, Any],
    cat_label: str,
) -> dict[str, Any]:
    """두 모델 조합에 특화된 결정론적 고유 분석 문단 및 추천 시나리오 생성."""
    ma = comp["metrics_a"]
    mb = comp["metrics_b"]

    watt_diff = abs(int(prod_a["watt_w"]) - int(prod_b["watt_w"]))
    low_watt_prod = prod_a if prod_a["watt_w"] <= prod_b["watt_w"] else prod_b
    high_watt_prod = prod_b if prod_a["watt_w"] <= prod_b["watt_w"] else prod_a

    noise_diff = abs(int(prod_a["noise_db"]) - int(prod_b["noise_db"]))
    quiet_prod = prod_a if prod_a["noise_db"] <= prod_b["noise_db"] else prod_b
    loud_prod = prod_b if prod_a["noise_db"] <= prod_b["noise_db"] else prod_a

    filter_diff = abs(int(prod_a["annual_filter_krw"]) - int(prod_b["annual_filter_krw"]))
    low_filter_prod = prod_a if prod_a["annual_filter_krw"] <= prod_b["annual_filter_krw"] else prod_b
    high_filter_prod = prod_b if prod_a["annual_filter_krw"] <= prod_b["annual_filter_krw"] else prod_a

    power_insight = (
        f"소비전력 차이는 {watt_diff}W입니다. {low_watt_prod['name']}({low_watt_prod['watt_w']}W)이 "
        f"{high_watt_prod['name']}({high_watt_prod['watt_w']}W)보다 전력 부담이 낮아 "
        f"하루 {comp['common_daily_hours']:.0f}시간 기준 월 전기요금 격차가 {comp['monthly_electricity_diff_krw']:,}원 발생합니다."
    )

    if noise_diff == 0:
        noise_insight = (
            f"두 {cat_label} 모델의 기준 소음은 모두 {prod_a['noise_db']}dB로 동일하여, "
            f"소음보다는 전력 소비와 소모품 관리 구조가 선택의 핵심 기준이 됩니다."
        )
    else:
        noise_insight = (
            f"기준 소음은 {quiet_prod['name']}({quiet_prod['noise_db']}dB)이 "
            f"{loud_prod['name']}({loud_prod['noise_db']}dB)보다 {noise_diff}dB 더 조용합니다. "
            f"침실·서재처럼 정숙성이 중요한 공간에서는 {quiet_prod['type']} 방식이 유리합니다."
        )

    if filter_diff == 0:
        filter_insight = (
            f"두 모델 모두 연간 소모품 비용이 {int(prod_a['annual_filter_krw']):,}원으로 동일해 "
            f"장기 유지비는 전적으로 전기요금 차이에서 갈립니다."
        )
    else:
        filter_insight = (
            f"연간 필터·소모품 비용은 {low_filter_prod['name']}({int(low_filter_prod['annual_filter_krw']):,}원)이 "
            f"{high_filter_prod['name']}({int(high_filter_prod['annual_filter_krw']):,}원) 대비 연 {filter_diff:,}원 적습니다. "
            f"3년 누적 소모품 격차는 {filter_diff * 3:,}원입니다."
        )

    cheaper_run = prod_a if comp["cheaper_running_id"] == prod_a["id"] else prod_b
    scenarios = [
        {
            "title": f"1) 장시간 연속 가동 및 전기요금 절감 우선 ({low_watt_prod['type']})",
            "body": (
                f"{low_watt_prod['name']}은 정격 {low_watt_prod['watt_w']}W 설계로 "
                f"연간 유지비가 {min(ma['annual_running_krw'], mb['annual_running_krw']) if low_watt_prod['id'] == cheaper_run['id'] else (ma['annual_running_krw'] if low_watt_prod['id'] == prod_a['id'] else mb['annual_running_krw']):,}원 수준입니다. "
                f"누진 구간 진입을 줄이려는 가구에 적합합니다."
            ),
        },
        {
            "title": f"2) 소모품 교체 번거로움 최소화 ({low_filter_prod['type']})",
            "body": (
                f"{low_filter_prod['name']}은 연간 필터 비용이 {int(low_filter_prod['annual_filter_krw']):,}원이며 "
                f"적용 기준은 '{low_filter_prod['tank_or_area']}'입니다. 정기 소모품 주문 부담을 줄이고 싶다면 고려해 볼 만합니다."
            ),
        },
        {
            "title": f"3) 공간 특성 및 정숙성 기준 ({quiet_prod['type']} vs {loud_prod['type']})",
            "body": (
                f"기준 공간 사양은 {prod_a['name']}({prod_a['tank_or_area']}) 대 "
                f"{prod_b['name']}({prod_b['tank_or_area']})입니다. "
                f"실제 배치 공간 면적과 취침 시간 가동 여부에 따라 아래 슬라이더로 사용시간을 직접 조정해 보세요."
            ),
        },
    ]

    return {
        "power_insight": power_insight,
        "noise_insight": noise_insight,
        "filter_insight": filter_insight,
        "scenarios": scenarios,
    }


def build_css() -> str:
    """완전 오프라인·무CDN 반응형 CSS 생성."""
    return """/* OntoCalc & Check — 오프라인 전용 스타일시트 (외부 CDN 0건) */
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --border: #e2e8f0;
  --text: #0f172a;
  --muted: #475569;
  --primary: #1d4ed8;
  --primary-dark: #1e40af;
  --accent: #047857;
  --accent-bg: #ecfdf5;
  --warn: #b45309;
  --warn-bg: #fffbeb;
  --danger: #b91c1c;
  --danger-bg: #fef2f2;
  --radius: 12px;
  --shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}

* {
  box-sizing: border-box;
}

html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: "Pretendard", "Malgun Gothic", "Apple SD Gothic Neo", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
}

a {
  color: var(--primary);
  text-decoration: none;
}
a:hover {
  text-decoration: underline;
}

.ftc-notice {
  background: #eff6ff;
  border-bottom: 2px solid #93c5fd;
  color: #1e3a8a;
  font-size: 0.9rem;
  font-weight: 600;
  padding: 12px 16px;
  text-align: center;
}

.site-header {
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  z-index: 20;
}

.header-inner {
  max-width: 1080px;
  margin: 0 auto;
  padding: 14px 20px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.brand {
  font-size: 1.15rem;
  font-weight: 800;
  color: var(--text);
  letter-spacing: -0.02em;
}
.brand span {
  color: var(--primary);
}

.nav-links {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 0.92rem;
  font-weight: 600;
}
.nav-links a {
  color: var(--muted);
}
.nav-links a:hover {
  color: var(--primary);
}

.container {
  max-width: 1080px;
  margin: 0 auto;
  padding: 24px 20px 56px;
}

.hero {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 28px 24px;
  margin-bottom: 24px;
  box-shadow: var(--shadow);
}
.hero h1 {
  margin: 0 0 10px;
  font-size: 1.7rem;
  line-height: 1.3;
  letter-spacing: -0.02em;
}
.hero p {
  margin: 0;
  color: var(--muted);
}

.badge-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}
.badge {
  display: inline-block;
  font-size: 0.8rem;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--surface-alt);
  color: var(--muted);
  border: 1px solid var(--border);
}
.badge-green {
  background: var(--accent-bg);
  color: var(--accent);
  border-color: #a7f3d0;
}
.badge-warn {
  background: var(--warn-bg);
  color: var(--warn);
  border-color: #fde68a;
}

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 18px 0 20px;
}
.filter-btn {
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  padding: 8px 14px;
  border-radius: 8px;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
}
.filter-btn.active {
  background: var(--primary);
  color: #ffffff;
  border-color: var(--primary);
}

.grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
  box-shadow: var(--shadow);
}
.card h2, .card h3 {
  margin-top: 0;
  letter-spacing: -0.01em;
}

.section-title {
  font-size: 1.25rem;
  margin: 28px 0 14px;
}

.compare-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 12px;
}
.compare-card h3 {
  font-size: 1.05rem;
  margin-bottom: 6px;
}
.meta-line {
  font-size: 0.86rem;
  color: var(--muted);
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
  border-radius: 10px;
  padding: 14px 16px;
}
.kpi-label {
  font-size: 0.82rem;
  color: var(--muted);
  font-weight: 600;
}
.kpi-value {
  font-size: 1.28rem;
  font-weight: 800;
  margin-top: 4px;
  color: var(--text);
}
.kpi-sub {
  font-size: 0.82rem;
  color: var(--accent);
  margin-top: 4px;
}

.table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.93rem;
}
th, td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
th {
  background: var(--surface-alt);
  font-weight: 700;
  color: var(--text);
}
tr:last-child td {
  border-bottom: none;
}

.calc-panel {
  background: #f8fafc;
  border: 2px solid #cbd5e1;
  border-radius: var(--radius);
  padding: 20px;
  margin: 24px 0;
}
.control-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin-top: 14px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field label {
  font-size: 0.88rem;
  font-weight: 700;
  color: var(--text);
}
.field input[type="number"],
.field input[type="date"],
.field input[type="text"],
.field select {
  padding: 9px 10px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  font-size: 0.95rem;
  background: #ffffff;
  color: var(--text);
}
.field input[type="range"] {
  width: 100%;
}
.field-hint {
  font-size: 0.8rem;
  color: var(--muted);
}
.field-warning {
  font-size: 0.84rem;
  color: var(--warn);
  font-weight: 600;
  min-height: 1.2em;
}

.btn, .btn-affiliate, .btn-disabled {
  display: inline-block;
  padding: 10px 16px;
  border-radius: 8px;
  font-size: 0.92rem;
  font-weight: 700;
  text-align: center;
  border: none;
  cursor: pointer;
}
.btn {
  background: var(--primary);
  color: #ffffff;
}
.btn:hover {
  background: var(--primary-dark);
  text-decoration: none;
}
.btn-affiliate {
  background: #0f766e;
  color: #ffffff;
}
.btn-affiliate:hover {
  background: #115e59;
  text-decoration: none;
}
.btn-disabled {
  background: #e2e8f0;
  color: #64748b;
  cursor: not-allowed;
}

.price-expired {
  color: var(--warn);
  font-weight: 700;
  font-size: 0.9rem;
}

.alert-box {
  padding: 14px 16px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  margin: 16px 0;
  font-size: 0.92rem;
}
.alert-warn {
  background: var(--warn-bg);
  border-color: #fcd34d;
  color: #92400e;
}
.alert-green {
  background: var(--accent-bg);
  border-color: #a7f3d0;
  color: #065f46;
}

.pros-cons {
  margin: 8px 0 0;
  padding-left: 18px;
}
.pros-cons li {
  margin-bottom: 5px;
}

.source-box {
  margin-top: 28px;
  padding: 16px 18px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 0.88rem;
  color: var(--muted);
}

.site-footer {
  border-top: 1px solid var(--border);
  background: var(--surface);
  margin-top: 40px;
  padding: 24px 20px;
  font-size: 0.86rem;
  color: var(--muted);
}
.footer-inner {
  max-width: 1080px;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 14px;
}
.footer-links {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}

@media (max-width: 820px) {
  .grid-2, .grid-3, .kpi-grid, .control-grid {
    grid-template-columns: 1fr;
  }
  .hero h1 {
    font-size: 1.38rem;
  }
}
"""


def build_js() -> str:
    """Python calculator.py와 100% 동일한 규칙 기반 실시간 인터랙티브 JS 생성."""
    return r"""/* OntoCalc & Check — 오프라인 규칙 기반 인터랙티브 연산기 (외부 의존성 0건) */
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

  /* 2. 비교 페이지 실시간 인터랙티브 계산기 (engine/calculator.py 와 100% 동일 공식) */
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

    function recalc() {
      var hours = Math.max(1, Math.min(24, parseFloat(hoursInput.value) || 8));
      var days = Math.max(1, Math.min(31, parseInt(daysInput.value, 10) || 30));
      var rate = Math.max(50, Math.min(600, parseFloat(rateInput.value) || 214.6));

      if (hoursValEl) hoursValEl.textContent = hours + "시간";
      if (daysValEl) daysValEl.textContent = days + "일";

      var ma = calcProductMetrics(payload.prod_a, payload.rules, hours, days, rate);
      var mb = calcProductMetrics(payload.prod_b, payload.rules, hours, days, rate);

      function setText(id, text) {
        var el = document.getElementById(id);
        if (el) el.textContent = text;
      }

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
      setText("a-score", ma.ontology_score.toFixed(1) + "점");
      setText("b-score", mb.ontology_score.toFixed(1) + "점");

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
    }

    hoursInput.addEventListener("input", recalc);
    daysInput.addEventListener("input", recalc);
    rateInput.addEventListener("input", recalc);
    rateInput.addEventListener("change", recalc);
  }

  /* 3. 전월세 전환 계산기 */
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
) -> str:
    """공통 HTML 레이아웃 렌더링."""
    site_name = config["site_name"]
    ftc_block = ""
    if show_ftc_notice and config.get("monetization_enabled", False):
        ftc_block = f'<div class="ftc-notice" role="note">{esc(config["ftc_disclosure_text"])}</div>\n'

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(title)} | {esc(site_name)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="stylesheet" href="{rel_prefix}assets/style.css">
</head>
<body>
{ftc_block}<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="{rel_prefix}index.html">Onto<span>Calc</span> &amp; Check</a>
    <nav class="nav-links" aria-label="주요 메뉴">
      <a href="{rel_prefix}index.html">가전 3년 TCO 비교</a>
      <a href="{rel_prefix}calc/jeonse-wolse.html">전월세 전환 계산기</a>
      <a href="{rel_prefix}about.html">계산 규칙 안내</a>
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
      외부 추적 스크립트·광고 CDN 없이 공개 규칙만으로 브라우저에서 계산합니다.
    </div>
    <div class="footer-links">
      <a href="{rel_prefix}about.html">소개</a>
      <a href="{rel_prefix}privacy.html">개인정보처리방침</a>
      <a href="{rel_prefix}terms.html">이용약관</a>
      <a href="{rel_prefix}disclaimer.html">면책 고지</a>
      <a href="{rel_prefix}contact.html">문의</a>
    </div>
  </div>
</footer>
<script src="{rel_prefix}assets/calc.js"></script>
</body>
</html>
"""


def render_affiliate_button(
    prod: dict[str, Any],
    config: dict[str, Any],
) -> tuple[str, bool]:
    """제휴 버튼 렌더링 및 활성 여부 반환."""
    allowed = config.get("allowed_affiliate_domains", [])
    monetization_on = bool(config.get("monetization_enabled", False))
    aff_url = prod.get("affiliate_url")

    if monetization_on and is_allowed_affiliate_url(aff_url, allowed):
        btn = (
            f'<a class="btn-affiliate" href="{esc(aff_url)}" target="_blank" '
            f'rel="sponsored noopener noreferrer" data-affiliate="true">'
            f'제휴처에서 현재가 확인</a>'
        )
        return btn, True

    label = (
        "제휴 기능 일시 중지됨"
        if not monetization_on
        else "제휴 링크 승인 대기 중 (비활성)"
    )
    return f'<button type="button" class="btn-disabled" disabled>{esc(label)}</button>', False


def render_compare_page(
    prod_a: dict[str, Any],
    prod_b: dict[str, Any],
    config: dict[str, Any],
    rules: dict[str, Any],
    now_dt: datetime,
) -> tuple[str, dict[str, Any]]:
    """1:1 모델 비교 정적 HTML 생성."""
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

    btn_a, active_a = render_affiliate_button(prod_a, config)
    btn_b, active_b = render_affiliate_button(prod_b, config)
    has_active_affiliate = active_a or active_b

    analysis = generate_pair_analysis(prod_a, prod_b, comp, cat_label)

    def render_price_cell(prod: dict[str, Any], is_fresh: bool) -> str:
        checked_str = format_checked_kst(prod["price_checked_at"])
        if is_fresh:
            return (
                f'<span data-product-price="{esc(prod["id"])}" data-price-rendered="true">'
                f'{fmt_krw(prod["price_krw"])}</span>'
                f'<div class="meta-line">조회 시각: {esc(checked_str)}</div>'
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

    # 만료 가격은 JS payload에서도 null로 마스킹해 HTML 소스 노출을 원천 차단
    payload = {
        "rules": rules,
        "prod_a": {
            "id": prod_a["id"],
            "name": prod_a["name"],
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
            "category": prod_b["category"],
            "watt_w": prod_b["watt_w"],
            "annual_filter_krw": prod_b["annual_filter_krw"],
            "noise_db": prod_b["noise_db"],
            "price_valid": fresh_b,
            "price_krw": prod_b["price_krw"] if fresh_b else None,
        },
    }
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    pros_a_html = "".join(f"<li>{esc(x)}</li>" for x in prod_a["pros"])
    cons_a_html = "".join(f"<li>{esc(x)}</li>" for x in prod_a["cons"])
    pros_b_html = "".join(f"<li>{esc(x)}</li>" for x in prod_b["pros"])
    cons_b_html = "".join(f"<li>{esc(x)}</li>" for x in prod_b["cons"])
    scenarios_html = "".join(
        f'<div class="card"><h3>{esc(sc["title"])}</h3><p>{esc(sc["body"])}</p></div>'
        for sc in analysis["scenarios"]
    )

    body = f"""
<section class="hero">
  <div class="meta-line"><a href="../index.html">홈</a> &gt; {esc(cat_label)} 1:1 3년 TCO 비교</div>
  <h1>{esc(prod_a["name"])} vs {esc(prod_b["name"])}</h1>
  <p>동일 사용 조건(일 {comp["common_daily_hours"]:.0f}시간 · 월 {elec_rules["default_days_per_month"]}일 · 연간 {cat_cfg["active_months_per_year"]}개월 가동)으로 월 전기요금, 연간 유지비, 3년 총소유비용(TCO)과 손익분기 개월 수를 비교합니다.</p>
  <div class="badge-row">
    <span class="badge">카테고리: {esc(cat_label)}</span>
    <span class="badge">규칙 버전: {esc(rules["rule_version"])}</span>
    <span class="badge badge-green">기준 확인일: {esc(prod_a["checked_date"])}</span>
  </div>
</section>

<section class="kpi-grid" aria-label="핵심 비교 요약">
  <div class="kpi-box">
    <div class="kpi-label">월 전기요금 차이</div>
    <div class="kpi-value" id="kpi-monthly-diff">{fmt_krw(comp["monthly_electricity_diff_krw"])}</div>
    <div class="kpi-sub">동일 가동시간 기준</div>
  </div>
  <div class="kpi-box">
    <div class="kpi-label">3년 총비용 차이</div>
    <div class="kpi-value" id="kpi-3yr-diff">{diff_3yr_display}</div>
    <div class="kpi-sub">전기+필터+기기(유효 시)</div>
  </div>
  <div class="kpi-box">
    <div class="kpi-label">초기 가격차 회수 손익분기</div>
    <div class="kpi-value" id="kpi-breakeven">{esc(be_display)}</div>
    <div class="kpi-sub">연간 {cat_cfg["active_months_per_year"]}가동개월 기준</div>
  </div>
</section>

<div class="alert-box alert-green" id="breakeven-summary">{esc(comp["break_even_summary"])}</div>

<h2 class="section-title">1. 핵심 스펙 및 3년 TCO 비교표</h2>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th>비교 항목</th>
        <th>{esc(prod_a["name"])}</th>
        <th>{esc(prod_b["name"])}</th>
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
        <td>{prod_a["watt_w"]}W</td>
        <td>{prod_b["watt_w"]}W</td>
      </tr>
      <tr>
        <td>기준 소음 / 용량·면적</td>
        <td>{prod_a["noise_db"]}dB · {esc(prod_a["tank_or_area"])}</td>
        <td>{prod_b["noise_db"]}dB · {esc(prod_b["tank_or_area"])}</td>
      </tr>
      <tr>
        <td>기준 기기 가격 (24시간 검증)</td>
        <td>{render_price_cell(prod_a, fresh_a)}</td>
        <td>{render_price_cell(prod_b, fresh_b)}</td>
      </tr>
      <tr>
        <td>월 추정 전력량 (kWh)</td>
        <td id="a-monthly-kwh">{ma["monthly_kwh"]:.2f} kWh</td>
        <td id="b-monthly-kwh">{mb["monthly_kwh"]:.2f} kWh</td>
      </tr>
      <tr>
        <td>월 추정 전기요금</td>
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
      <tr>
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
        <td>현재가 확인</td>
        <td>{btn_a}</td>
        <td>{btn_b}</td>
      </tr>
    </tbody>
  </table>
</div>

<section class="calc-panel" aria-label="실시간 전기요금 및 TCO 재계산기">
  <h2>2. 우리 집 사용 패턴 실시간 계산기</h2>
  <p class="meta-line">슬라이더와 전기 단가를 변경하면 Python 규칙 엔진과 동일한 공식으로 즉시 재계산됩니다.</p>
  <div class="control-grid">
    <div class="field">
      <label for="input-daily-hours">하루 사용시간: <span id="val-daily-hours">{int(comp["common_daily_hours"])}시간</span></label>
      <input type="range" id="input-daily-hours" min="1" max="24" step="1" value="{int(comp["common_daily_hours"])}">
      <span class="field-hint">1시간 ~ 24시간 조절</span>
    </div>
    <div class="field">
      <label for="input-days-month">월 사용일수: <span id="val-days-month">{elec_rules["default_days_per_month"]}일</span></label>
      <input type="range" id="input-days-month" min="1" max="31" step="1" value="{elec_rules["default_days_per_month"]}">
      <span class="field-hint">1일 ~ 31일 조절</span>
    </div>
    <div class="field">
      <label for="input-marginal-rate">주택용 전력 한계단가 (원/kWh)</label>
      <select id="input-marginal-rate">
        <option value="120.0">1단계 (200kWh 이하 · 120.0원)</option>
        <option value="214.6" selected>2단계 (201~400kWh · 214.6원, 기본)</option>
        <option value="307.3">3단계 (400kWh 초과 · 307.3원)</option>
      </select>
      <span class="field-hint">기후환경·연료비조정·부가세 10%·기금 3.7% 자동 가산</span>
    </div>
  </div>
</section>

<h2 class="section-title">3. 방식별 차이점 및 실사용 분석</h2>
<div class="card">
  <p><strong>전력 소비 구조:</strong> {esc(analysis["power_insight"])}</p>
  <p><strong>소음 및 공간 적합성:</strong> {esc(analysis["noise_insight"])}</p>
  <p><strong>소모품 유지 구조:</strong> {esc(analysis["filter_insight"])}</p>
</div>

<h2 class="section-title">4. 두 모델 장단점 대조</h2>
<div class="grid-2">
  <div class="card">
    <h3>{esc(prod_a["name"])}</h3>
    <p class="meta-line">장점</p>
    <ul class="pros-cons">{pros_a_html}</ul>
    <p class="meta-line">유의점</p>
    <ul class="pros-cons">{cons_a_html}</ul>
  </div>
  <div class="card">
    <h3>{esc(prod_b["name"])}</h3>
    <p class="meta-line">장점</p>
    <ul class="pros-cons">{pros_b_html}</ul>
    <p class="meta-line">유의점</p>
    <ul class="pros-cons">{cons_b_html}</ul>
  </div>
</div>

<h2 class="section-title">5. 사용 상황별 선택 시나리오</h2>
<div class="grid-3">
  {scenarios_html}
</div>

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
    title = f"{prod_a['name']} vs {prod_b['name']} 전기요금·3년 TCO 비교"
    desc = f"{prod_a['type']}과 {prod_b['type']}의 월 전기요금, 연간 유지비, 3년 TCO 및 손익분기 개월 수를 공개 규칙으로 비교합니다."
    page_html = render_layout(
        title=title,
        description=desc,
        body_html=body,
        config=config,
        rel_prefix="../",
        show_ftc_notice=has_active_affiliate,
    )
    meta = {
        "slug": f"compare/{prod_a['id']}-vs-{prod_b['id']}.html",
        "category": prod_a["category"],
        "category_label": cat_label,
        "title": f"{prod_a['name']} vs {prod_b['name']}",
        "type_pair": f"{prod_a['type']} vs {prod_b['type']}",
        "monthly_elec_diff_krw": comp["monthly_electricity_diff_krw"],
        "running_3yr_diff_krw": comp["running_3yr_diff_krw"],
        "break_even_display": be_display,
        "has_active_affiliate": has_active_affiliate,
    }
    return page_html, meta


def render_jeonse_wolse_page(config: dict[str, Any], rules: dict[str, Any]) -> str:
    """트랙 A 신뢰용 전월세 전환·월세 부담 실시간 계산기 페이지 생성."""
    jw = rules["jeonse_wolse"]
    sample = calculate_jeonse_to_wolse(
        jeonse_deposit_krw=300_000_000,
        target_deposit_krw=100_000_000,
        base_rate_percent=jw["default_base_rate_percent"],
        rules=rules,
    )
    jw_payload = json.dumps(jw, ensure_ascii=False).replace("</", "<\\/")

    body = f"""
<section class="hero">
  <div class="meta-line"><a href="../index.html">홈</a> &gt; 주거 금융 규칙 계산기</div>
  <h1>전월세 전환율 · 월세 부담 실시간 계산기</h1>
  <p>주택임대차보호법 법정 전환율 상한(연 {jw["legal_cap_percent"]:.1f}%와 한국은행 기준금리 + {jw["legal_addon_percent"]:.1f}%p 중 낮은 비율)을 기준으로 전세↔월세 환산 금액과 상한 초과 여부를 투명하게 점검합니다.</p>
  <div class="badge-row">
    <span class="badge">규칙 버전: {esc(rules["rule_version"])}</span>
    <span class="badge badge-green">법령 확인일: {esc(jw["checked_date"])}</span>
    <span class="badge">서버 전송 0건 · 브라우저 즉시 연산</span>
  </div>
</section>

<section class="calc-panel" aria-label="전세에서 월세 전환 계산기">
  <h2>1. 전세 → 반전세·월세 전환 계산</h2>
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
      <label for="jw-custom-rate">임대인 제시 전환율 (%, 비워두면 법정 상한 적용)</label>
      <input type="number" id="jw-custom-rate" min="0.1" max="20" step="0.1" placeholder="예: 5.0">
      <span class="field-hint">법정 상한 초과 여부 자동 경고</span>
    </div>
    <div class="field">
      <label for="contract-date">계약 기준일 (YYYY-MM-DD)</label>
      <input type="date" id="contract-date" min="1900-01-01" max="2099-12-31" value="{esc(rules["effective_date"])}">
      <span class="field-warning" id="contract-date-msg" role="alert"></span>
    </div>
  </div>

  <div class="kpi-grid">
    <div class="kpi-box">
      <div class="kpi-label">법정 전환율 상한 / 적용율</div>
      <div class="kpi-value"><span id="jw-out-legal-rate">{sample["legal_max_rate_percent"]:.2f}%</span> / <span id="jw-out-applied-rate">{sample["applied_rate_percent"]:.2f}%</span></div>
      <div class="kpi-sub">기준금리 + {jw["legal_addon_percent"]:.1f}%p 캡</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-label">추정 월세</div>
      <div class="kpi-value" id="jw-out-monthly">{fmt_krw(sample["monthly_rent_krw"])}</div>
      <div class="kpi-sub">연간 <span id="jw-out-annual">{fmt_krw(sample["annual_rent_krw"])}</span></div>
    </div>
    <div class="kpi-box">
      <div class="kpi-label">2년 계약 누적 월세</div>
      <div class="kpi-value" id="jw-out-2yr">{fmt_krw(sample["two_year_rent_krw"])}</div>
      <div class="kpi-sub">24개월 단순 합산</div>
    </div>
  </div>
  <div id="jw-cap-alert" class="alert-box alert-green">적용 전환율({sample["applied_rate_percent"]:.2f}%)이 법정 상한({sample["legal_max_rate_percent"]:.2f}%) 범위 이내입니다.</div>
</section>

<section class="calc-panel" aria-label="월세에서 전세 환산 계산기">
  <h2>2. 월세 → 전세 보증금 역산</h2>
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
      <div class="kpi-label">활용 팁</div>
      <div class="kpi-value" style="font-size:1rem;">전세대출 금리와 비교</div>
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
    <div class="field" style="justify-content:flex-end;">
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
    """메인 허브 index.html 생성."""
    cards_html = []
    for item in compare_metas:
        cards_html.append(
            f"""<article class="card compare-card" data-card-category="{esc(item["category"])}">
  <div>
    <span class="badge">{esc(item["category_label"])}</span>
    <span class="badge badge-green">{esc(item["type_pair"])}</span>
    <h3 style="margin-top:10px;">{esc(item["title"])}</h3>
    <p class="meta-line">월 전기요금 격차 약 {item["monthly_elec_diff_krw"]:,}원 · 3년 유지비 격차 {item["running_3yr_diff_krw"]:,}원 · 손익분기 {esc(item["break_even_display"])}</p>
  </div>
  <div>
    <a class="btn" href="{esc(item["slug"])}">상세 비교 및 실시간 계산</a>
  </div>
</article>"""
        )

    body = f"""
<section class="hero">
  <h1>{esc(config["site_name"])}</h1>
  <p>{esc(config["site_tagline"])}</p>
  <div class="badge-row">
    <span class="badge">규칙 버전 {esc(rules["rule_version"])}</span>
    <span class="badge">기준 확인일 {esc(rules["effective_date"])}</span>
    <span class="badge badge-green">비교 페이지 {len(compare_metas)}종 운영 중</span>
  </div>
</section>

<section class="card" style="margin-bottom:24px;">
  <h2>주거 금융 규칙 계산기 (트랙 A)</h2>
  <p>전세 보증금 일부를 월세로 전환할 때 법정 전환율 상한(기준금리 + 2.0%p)을 초과하는지 즉시 확인하세요.</p>
  <a class="btn" href="calc/jeonse-wolse.html">전월세 전환·월세 부담 계산기 열기</a>
</section>

<h2 class="section-title">12월 계절 가전 1:1 3년 TCO 비교 허브</h2>
<div class="filter-bar" role="group" aria-label="카테고리 필터">
  <button type="button" class="filter-btn active" data-filter-category="all">전체 ({len(compare_metas)})</button>
  <button type="button" class="filter-btn" data-filter-category="humidifier">가습기</button>
  <button type="button" class="filter-btn" data-filter-category="air_purifier">공기청정기</button>
  <button type="button" class="filter-btn" data-filter-category="heater">저전력 전기히터</button>
</div>

<section class="grid-2" aria-label="1:1 비교 페이지 목록">
  {"".join(cards_html)}
</section>

<section class="source-box">
  <strong>운영 투명성 안내</strong><br>
  · 모든 수치는 한국전력공사 주택용 전력(저압) 단가와 공개 법령 기준을 바탕으로 결정론적 규칙으로 산출됩니다.<br>
  · 가격 정보는 확인 시각 기준 {config["price_max_age_hours"]}시간이 경과하면 자동으로 숨김 처리됩니다.<br>
  · 기준 확인일: {esc(rules["effective_date"])} · 규칙 버전: {esc(rules["rule_version"])}
</section>
"""
    return render_layout(
        title="가전 3년 TCO · 전월세 전환 온톨로지 계산기",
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
    <li><strong>외부 스크립트 비사용</strong>: 모든 계산은 사용자 브라우저 내부에서 오프라인으로 즉시 실행됩니다.</li>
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

    # 정적 자산 기록
    (dist_dir / "assets" / "style.css").write_text(build_css(), encoding="utf-8")
    (dist_dir / "assets" / "calc.js").write_text(build_js(), encoding="utf-8")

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
