import {describe, it, expect} from 'vitest';
import {describeRoute, routeSummary} from './routeText';

const walk = (seconds: number | null, distance_meters: number | null = 200) =>
  ({mode: 'walk', instructions: '', seconds, distance_meters, points: []});
const ride = (line: string, vehicle: string, from: string, to: string, stops: number) =>
  ({mode: 'transit', instructions: '', seconds: 600, distance_meters: 4000, points: [], line, vehicle,
    headsign: `${line} terminal`, departure_stop: from, arrival_stop: to, stop_count: stops});

describe('Google transit route text', () => {
  const parts = [walk(300), ride('X', 'SUBWAY', 'Example St', 'Sample Sq', 5), walk(240),
    ride('Y', 'BUS', 'Sample Sq East', 'Demo Ave', 3), walk(180)];

  it('says where to board, how many stops, where to transfer and where to get off', () => {
    const lines = describeRoute(parts);
    expect(lines[0]).toBe('从起点步行约 5 分钟，200 米。');
    expect(lines[1]).toBe('在「Example St」上车，乘地铁 X（开往 X terminal），坐 5 站，到「Sample Sq」下车。');
    expect(lines[2]).toBe('第 1 次换乘：从「Sample Sq」走到「Sample Sq East」（步行约 4 分钟），在「Sample Sq East」上车，乘公交车 Y（开往 Y terminal），坐 3 站，到「Demo Ave」下车。');
    expect(lines[3]).toBe('到终点步行约 3 分钟，200 米。');
    expect(lines).toHaveLength(4);
    expect(routeSummary(parts)).toBe('乘车 2 程，换乘 1 次，步行合计约 12 分钟');
  });

  it('marks same-stop transfers and keeps unknown walking time unknown', () => {
    const same = [ride('X', 'SUBWAY', 'A', 'B', 2), ride('Z', 'SUBWAY', 'B', 'C', 4), walk(null, null)];
    expect(describeRoute(same)[1]).toMatch(/^第 1 次换乘：同站换乘，在「B」上车/);
    expect(routeSummary(same)).toBe('乘车 2 程，换乘 1 次，步行合计时长未知');
    expect(describeRoute(parts, true)[2]).toMatch(/^Transfer 1: walk from Sample Sq to Sample Sq East \(about 4 min\), then Take bus Y/);
  });

  it('has no transit summary for a walking-only route', () => {
    expect(routeSummary([walk(900)])).toBeNull();
  });
});
