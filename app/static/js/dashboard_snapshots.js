/* The month selector also gives touch and keyboard users access to every value. */
(function () {
    "use strict";

    const monthSelect = document.getElementById("dashboard-snapshot-month");
    const countOutput = document.getElementById("dashboard-snapshot-count");
    const canvas = document.getElementById("dashboard-snapshot-chart");
    if (!monthSelect || !countOutput || !canvas) return;

    const months = Array.from(monthSelect.options);
    const counts = months.map(option => Number(option.dataset.count));
    let chart;

    function updateMonth(index) {
        monthSelect.selectedIndex = index;
        const count = counts[index];
        countOutput.textContent = count + (count === 1 ? " snapshot" : " snapshots");
        if (chart) chart.update("none");
    }

    function colors() {
        const style = getComputedStyle(canvas);
        return {
            accent: style.getPropertyValue("--dashboard-accent").trim(),
            wash: style.getPropertyValue("--dashboard-accent-wash").trim(),
            text: style.getPropertyValue("--dashboard-chart-text").trim(),
            grid: style.getPropertyValue("--dashboard-chart-grid").trim(),
            surface: style.getPropertyValue("--dashboard-chart-surface").trim(),
        };
    }

    monthSelect.addEventListener("change", () => updateMonth(monthSelect.selectedIndex));
    updateMonth(counts.map(count => count > 0).lastIndexOf(true));
    if (!window.Chart) return;

    const palette = colors();
    chart = new Chart(canvas, {
        type: "line",
        data: {
            labels: months.map(option => option.textContent.trim()),
            datasets: [{
                label: "Saved snapshots",
                data: counts,
                borderColor: palette.accent,
                backgroundColor: palette.wash,
                borderWidth: 2,
                tension: 0.25,
                cubicInterpolationMode: "monotone",
                fill: true,
                pointRadius: ({dataIndex}) => dataIndex === monthSelect.selectedIndex ? 5 : 2,
                pointBackgroundColor: ({dataIndex}) =>
                    dataIndex === monthSelect.selectedIndex ? colors().surface : palette.accent,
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
            plugins: {legend: {display: false}},
            scales: {
                x: {grid: {display: false}, ticks: {color: palette.text, maxRotation: 0}},
                y: {beginAtZero: true, grid: {color: palette.grid}, ticks: {color: palette.text, precision: 0}},
            },
        },
    });

    new MutationObserver(() => {
        const palette = colors();
        chart.data.datasets[0].borderColor = palette.accent;
        chart.data.datasets[0].backgroundColor = palette.wash;
        chart.options.scales.x.ticks.color = palette.text;
        chart.options.scales.y.ticks.color = palette.text;
        chart.options.scales.y.grid.color = palette.grid;
        chart.update("none");
    }).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
})();
