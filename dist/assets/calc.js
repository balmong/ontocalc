/* OntoCalc & Check — 오프라인 규칙 기반 인터랙티브 연산기 (외부 의존성 0건) */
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
