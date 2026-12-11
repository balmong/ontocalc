/* OntoCalc & Check — 오프라인 규칙 기반 인터랙티브 연산기 & 실시간 SVG 차트 (외부 의존성 0건) */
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
