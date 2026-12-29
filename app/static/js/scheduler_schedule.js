(function (root) {
    'use strict';

    const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
    const MAX_TIMES = 24;

    function expandField(field, max, names = []) {
        const values = new Set();
        const parseValue = value => names.includes(value) ? names.indexOf(value)
            : /^\d+$/.test(value) ? Number(value) : NaN;
        for (const part of field.toLowerCase().split(',')) {
            const [range, rawStep, extra] = part.split('/');
            const step = rawStep === undefined ? 1 : /^\d+$/.test(rawStep) ? Number(rawStep) : NaN;
            if (extra !== undefined || !Number.isInteger(step) || step < 1 || step > max + 1) return null;
            let first = 0;
            let last = max;
            if (range !== '*') {
                const [start, end, extraRange] = range.split('-');
                if (extraRange !== undefined || (rawStep !== undefined && /[a-z]/.test(range))) return null;
                first = parseValue(start);
                last = end === undefined ? (rawStep === undefined ? first : max) : parseValue(end);
            }
            if (!Number.isInteger(first) || !Number.isInteger(last) || first < 0 || last > max || first > last) return null;
            if (rawStep !== undefined && step > last - first) return null;
            for (let value = first; value <= last; value += step) values.add(value);
        }
        return [...values].sort((a, b) => a - b);
    }

    function parseWeekly(expression) {
        const fields = expression.trim().split(/\s+/);
        if (fields.length !== 5 || fields[2] !== '*' || fields[3] !== '*') return null;
        const minutes = expandField(fields[0], 59);
        const hours = expandField(fields[1], 23);
        const days = expandField(fields[4], 6, DAYS);
        if (!minutes || !hours || !days || hours.length * minutes.length > MAX_TIMES) return null;
        const times = hours.flatMap(hour => minutes.map(minute =>
            String(hour).padStart(2, '0') + ':' + String(minute).padStart(2, '0')));
        return {times, days: days.map(day => DAYS[day])};
    }

    function buildWeekly(times, days) {
        if (!days.length || days.some(day => !DAYS.includes(day))) return {error: 'Select at least one day.'};
        if (!times.length || times.length > MAX_TIMES || times.some(time => !/^([01]\d|2[0-3]):[0-5]\d$/.test(time))) {
            return {error: 'Enter a valid time for every run.'};
        }
        const unique = [...new Set(times)];
        const hours = [...new Set(unique.map(time => Number(time.slice(0, 2))))].sort((a, b) => a - b);
        const minutes = [...new Set(unique.map(time => Number(time.slice(3))))].sort((a, b) => a - b);
        if (hours.length * minutes.length !== unique.length) {
            return {error: 'Use the same minutes for each selected hour, or include every hour/minute combination.'};
        }
        const selected = DAYS.filter(day => days.includes(day));
        const expression = `${minutes.join(',')} ${hours.join(',')} * * ${selected.length === 7 ? '*' : selected.join(',')}`;
        if (expression.length > 100) return {error: 'This schedule is too long. Use advanced mode.'};
        return {expression};
    }

    function init() {
        const mode = document.getElementById('schedule-mode');
        const trigger = document.getElementById('trigger_type');
        const intervalOptions = document.querySelector('.interval-options');
        const interval = document.getElementById('interval_seconds');
        const cronOptions = document.querySelector('.cron-options');
        const weekly = document.getElementById('weekly-schedule');
        const expression = document.getElementById('cron_expression');
        const days = Array.from(document.querySelectorAll('.schedule-day'));
        const times = document.getElementById('schedule-times');
        const addTime = document.getElementById('schedule-add-time');
        const validation = document.getElementById('schedule-validation');
        const savedInterval = interval.value;
        let needsWeeklyEdit = false;
        const intervalFallback = document.createElement('input');
        intervalFallback.type = 'hidden';
        intervalFallback.name = interval.name;
        intervalFallback.value = savedInterval;
        interval.after(intervalFallback);

        function timeInputs() {
            return Array.from(times.querySelectorAll('input[type="time"]'));
        }

        function syncWeekly() {
            const inputs = timeInputs();
            const active = mode.value === 'weekly';
            const result = needsWeeklyEdit
                ? {error: 'This expression requires advanced mode. Choose days or times to create a new weekly schedule.'}
                : buildWeekly(inputs.map(input => input.value), days.filter(day => day.checked).map(day => day.value));
            inputs.forEach((input, index) => {
                input.disabled = !active;
                input.required = active;
                input.id = index === 0 ? 'schedule-time' : `schedule-time-${index + 1}`;
                input.setAttribute('aria-label', `Run time ${index + 1}`);
                input.setCustomValidity(active && index === 0 ? result.error || '' : '');
            });
            times.querySelectorAll('button').forEach(button => { button.disabled = inputs.length <= 1; });
            addTime.disabled = inputs.length >= MAX_TIMES;
            validation.textContent = active ? result.error || '' : '';
            validation.classList.toggle('text-danger', active && Boolean(result.error));
            if (active && result.expression) expression.value = result.expression;
        }

        function weeklyEdited() {
            needsWeeklyEdit = false;
            syncWeekly();
        }

        function appendTime(value) {
            const group = document.createElement('div');
            group.className = 'input-group input-group-sm scheduler-time';
            const input = document.createElement('input');
            input.type = 'time';
            input.className = 'form-control';
            input.value = value;
            input.addEventListener('input', weeklyEdited);
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'btn btn-outline-secondary';
            remove.setAttribute('aria-label', 'Remove run time');
            remove.title = 'Remove run time';
            remove.innerHTML = '<i class="bi bi-x-lg" aria-hidden="true"></i>';
            remove.addEventListener('click', () => { group.remove(); weeklyEdited(); });
            group.append(input, remove);
            times.appendChild(group);
        }

        function loadWeekly(schedule) {
            times.replaceChildren();
            schedule.times.forEach(appendTime);
            days.forEach(day => { day.checked = schedule.days.includes(day.value); });
        }

        function showMode() {
            const isInterval = mode.value === 'interval';
            const isWeekly = mode.value === 'weekly';
            trigger.value = isInterval ? 'interval' : 'cron';
            intervalOptions.hidden = !isInterval;
            interval.disabled = !isInterval;
            interval.required = isInterval;
            intervalFallback.disabled = isInterval;
            weekly.hidden = !isWeekly;
            cronOptions.hidden = mode.value !== 'advanced';
            expression.readOnly = mode.value !== 'advanced';
            expression.required = mode.value === 'advanced';
            days.forEach(day => { day.disabled = !isWeekly; });
            syncWeekly();
        }

        const parsed = parseWeekly(expression.value);
        const fallback = {times: ['02:00'], days: DAYS};
        loadWeekly(parsed || fallback);
        mode.value = trigger.value === 'interval' ? 'interval' : parsed ? 'weekly' : 'advanced';
        const original = expression.value;
        showMode();
        expression.value = original; // loading the page must preserve the exact stored expression

        mode.addEventListener('change', () => {
            if (mode.value === 'weekly') {
                const schedule = parseWeekly(expression.value);
                needsWeeklyEdit = !schedule;
                loadWeekly(schedule || fallback);
            } else {
                needsWeeklyEdit = false;
            }
            showMode();
        });
        days.forEach(day => day.addEventListener('change', weeklyEdited));
        addTime.addEventListener('click', () => {
            if (timeInputs().length >= MAX_TIMES) return;
            appendTime('');
            weeklyEdited();
            timeInputs().at(-1).focus();
        });
    }

    const api = {parseWeekly, buildWeekly, init};
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.SchedulerSchedule = api;
})(typeof window === 'undefined' ? globalThis : window);
