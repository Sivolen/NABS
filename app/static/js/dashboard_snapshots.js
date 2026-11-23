/* The month selector also gives touch and keyboard users access to every value. */
(function () {
    "use strict";

    const monthSelect = document.getElementById("dashboard-snapshot-month");
    const countOutput = document.getElementById("dashboard-snapshot-count");
    const changeOutput = document.getElementById("dashboard-snapshot-change");
    const canvas = document.getElementById("dashboard-snapshot-chart");
    if (!monthSelect || !countOutput || !changeOutput || !canvas) return;

    const months = Array.from(monthSelect.options);
    const labels = months.map(option => option.textContent.trim());
    const counts = months.map(option => Number(option.dataset.count));
    let chart;

    function updateMonth(index) {
        monthSelect.selectedIndex = index;
        const count = counts[index];
        countOutput.textContent = count + (count === 1 ? " snapshot" : " snapshots");
        if (index > 0) {
            const difference = count - counts[index - 1];
            const previousMonth = labels[index - 1];
            changeOutput.textContent = difference === 0
                ? "Same as " + previousMonth
                : (difference > 0 ? "+" : "−") + Math.abs(difference) + " vs " + previousMonth;
        } else {
            changeOutput.textContent = "";
        }
        if (chart) chart.update("none");
    }

    function colors() {
        const style = getComputedStyle(canvas);
        return {
            accent: style.getPropertyValue("--dashboard-accent").trim(),
            text: style.getPropertyValue("--dashboard-chart-text").trim(),
            grid: style.getPropertyValue("--dashboard-chart-grid").trim(),
            surface: style.getPropertyValue("--dashboard-chart-surface").trim(),
        };
    }

    monthSelect.addEventListener("change", () => updateMonth(monthSelect.selectedIndex));
    updateMonth(counts.map(count => count > 0).lastIndexOf(true));
    if (!window.Chart) return;

    let palette = colors();
    chart = new Chart(canvas, {
        type: "line",
        plugins: [{
            id: "selectedSnapshotMonth",
            beforeDatasetsDraw({ctx, scales, chartArea}) {
                const x = scales.x.getPixelForValue(monthSelect.selectedIndex);
                ctx.save();
                ctx.strokeStyle = palette.accent;
                ctx.globalAlpha = 0.45;
                ctx.setLineDash([3, 4]);
                ctx.beginPath();
                ctx.moveTo(x, chartArea.top);
                ctx.lineTo(x, chartArea.bottom);
                ctx.stroke();
                ctx.restore();
            },
        }],
        data: {
            labels,
            datasets: [{
                label: "Saved snapshots",
                data: counts,
                borderColor: palette.accent,
                backgroundColor: palette.accent,
                borderWidth: 2,
                tension: 0.25,
                cubicInterpolationMode: "monotone",
                fill: false,
                pointRadius: ({dataIndex}) => dataIndex === monthSelect.selectedIndex ? 5 : 3,
                pointBackgroundColor: ({dataIndex}) =>
                    dataIndex === monthSelect.selectedIndex ? palette.surface : palette.accent,
                pointBorderColor: palette.accent,
                pointHoverRadius: 6,
            }],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            interaction: {mode: "index", intersect: false},
            onClick(_event, points) {
                if (points.length) updateMonth(points[0].index);
            },
            plugins: {
                legend: {display: false},
                tooltip: {
                    backgroundColor: palette.surface,
                    titleColor: palette.text,
                    bodyColor: palette.text,
                    borderColor: palette.grid,
                    borderWidth: 1,
                    displayColors: false,
                    callbacks: {label: ({formattedValue}) => formattedValue + " saved"},
                },
            },
            scales: {
                x: {grid: {display: false}, ticks: {color: palette.text, maxRotation: 0}},
                y: {beginAtZero: true, grid: {color: palette.grid}, ticks: {color: palette.text, precision: 0, maxTicksLimit: 5}},
            },
        },
    });

    new MutationObserver(() => {
        palette = colors();
        const tooltip = chart.options.plugins.tooltip;
        tooltip.backgroundColor = palette.surface;
        tooltip.titleColor = palette.text;
        tooltip.bodyColor = palette.text;
        tooltip.borderColor = palette.grid;
        chart.options.scales.x.ticks.color = palette.text;
        chart.options.scales.y.ticks.color = palette.text;
        chart.options.scales.y.grid.color = palette.grid;
        chart.update("none");
    }).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
})();
