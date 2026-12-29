const test = require('node:test');
const assert = require('node:assert/strict');
const {parseWeekly, buildWeekly} = require('../../app/static/js/scheduler_schedule.js');

test('weekday range and stepped hours from an existing schedule are editable', () => {
    const schedule = parseWeekly('0 9-21/4 * * MON-FRI');
    assert.deepEqual(schedule, {
        times: ['09:00', '13:00', '17:00', '21:00'],
        days: ['mon', 'tue', 'wed', 'thu', 'fri'],
    });
    assert.deepEqual(parseWeekly(buildWeekly(schedule.times, schedule.days).expression), schedule);
});

test('numeric weekday values follow APScheduler Monday-first convention', () => {
    assert.deepEqual(parseWeekly('15 8,17 * * 0,2,6'), {
        times: ['08:15', '17:15'], days: ['mon', 'wed', 'sun'],
    });
});

test('multiple minutes and hours round trip when the combination is exact', () => {
    const schedule = parseWeekly('0,30 8,12 * * *');
    const generated = buildWeekly(schedule.times, schedule.days);
    assert.deepEqual(parseWeekly(generated.expression), schedule);
    assert.ok(buildWeekly(['08:00', '12:30'], ['mon']).error);
});

test('complex calendars stay in advanced mode and invalid values are rejected', () => {
    for (const expression of ['0 9 1 * *', '0 9 * 1 *', '* * * * *', '61 9 * * *', '0 25 * * mon', '0 9 * * unknown']) {
        assert.equal(parseWeekly(expression), null, expression);
    }
    assert.ok(buildWeekly(['09:00'], []).error);
    assert.ok(buildWeekly([''], ['mon']).error);
});
