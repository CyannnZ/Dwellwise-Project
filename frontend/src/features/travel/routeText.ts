import type {Schema} from '../../api/client';

type Part = Schema['RoutePart'];

const vehicles: Record<string, [string, string]> = {
  SUBWAY: ['subway', '地铁'], METRO_RAIL: ['metro', '地铁'], BUS: ['bus', '公交车'], INTERCITY_BUS: ['coach', '城际巴士'],
  TROLLEYBUS: ['trolleybus', '无轨电车'], RAIL: ['train', '火车'], HEAVY_RAIL: ['train', '火车'],
  COMMUTER_TRAIN: ['commuter train', '通勤火车'], HIGH_SPEED_TRAIN: ['high-speed train', '高铁'],
  LIGHT_RAIL: ['light rail', '轻轨'], TRAM: ['tram', '有轨电车'], MONORAIL: ['monorail', '单轨'],
  FERRY: ['ferry', '渡轮'], CABLE_CAR: ['cable car', '缆车'], GONDOLA_LIFT: ['gondola', '缆车'], FUNICULAR: ['funicular', '缆索铁路'],
};

const minutes = (seconds: number | null | undefined, en: boolean) =>
  seconds == null ? (en ? 'unknown time' : '时长未知') : en ? `about ${Math.max(1, Math.round(seconds / 60))} min` : `约 ${Math.max(1, Math.round(seconds / 60))} 分钟`;

const clock = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'}) : null;

function vehicle(part: Part, en: boolean) {
  const known = part.vehicle ? vehicles[part.vehicle] : undefined;
  return known ? known[en ? 0 : 1] : en ? 'transit' : '公共交通';
}

function ride(part: Part, en: boolean) {
  const line = [vehicle(part, en), part.line].filter(Boolean).join(' ');
  const toward = part.headsign ? (en ? ` toward ${part.headsign}` : `（开往 ${part.headsign}）`) : '';
  const board = part.departure_stop ?? (en ? 'an unnamed stop' : '未注明站点');
  const alight = part.arrival_stop ?? (en ? 'an unnamed stop' : '未注明站点');
  const stops = part.stop_count != null ? (en ? `, ${part.stop_count} stops` : `，坐 ${part.stop_count} 站`) : '';
  const times = [clock(part.departs_at), clock(part.arrives_at)];
  const when = times[0] && times[1] ? (en ? ` (${times[0]} → ${times[1]})` : `（${times[0]} 发车，${times[1]} 到站）`) : '';
  return en ? `Take ${line}${toward} from ${board} to ${alight}${stops}${when}.`
    : `在「${board}」上车，乘${line}${toward}${stops}，到「${alight}」下车${when}。`;
}

/** Plain-language steps that say where each ride starts, where to change and where to get off. */
export function describeRoute(parts: Part[], en = false): string[] {
  const lines: string[] = [];
  let rides = 0;
  let lastAlight: string | null | undefined;
  let transferWalk: Part | undefined;
  parts.forEach((part, i) => {
    if (part.mode === 'transit') {
      rides += 1;
      let change = '';
      if (rides > 1) {
        const walk = transferWalk ? (en ? ` (${minutes(transferWalk.seconds, en)})` : `（步行${minutes(transferWalk.seconds, en)}）`) : '';
        const moved = transferWalk || (lastAlight && part.departure_stop && lastAlight !== part.departure_stop);
        change = en
          ? `Transfer ${rides - 1}: ` + (moved ? `walk from ${lastAlight ?? 'the last stop'} to ${part.departure_stop ?? 'the next stop'}${walk}, then ` : 'same stop, ')
          : `第 ${rides - 1} 次换乘：` + (moved ? `从「${lastAlight ?? '上一站'}」走到「${part.departure_stop ?? '下一站'}」${walk}，` : '同站换乘，');
      }
      lines.push(change + ride(part, en));
      lastAlight = part.arrival_stop;
      transferWalk = undefined;
      return;
    }
    if (part.mode === 'walk') {
      const between = rides > 0 && parts.slice(i + 1).some(next => next.mode === 'transit');
      if (between) { transferWalk = part; return; } // Folded into the next transfer line.
      const distance = part.distance_meters != null ? (en ? `, ${Math.round(part.distance_meters)} m` : `，${Math.round(part.distance_meters)} 米`) : '';
      const where = i === 0 ? (en ? 'from the start' : '从起点') : i === parts.length - 1 ? (en ? 'to the destination' : '到终点') : '';
      lines.push(en ? `Walk ${where} ${minutes(part.seconds, en)}${distance}.`.replace('  ', ' ')
        : `${where}步行${minutes(part.seconds, en)}${distance}。`);
      return;
    }
    lines.push(part.instructions || (en ? `Drive ${minutes(part.seconds, en)}.` : `驾车${minutes(part.seconds, en)}。`));
  });
  return lines;
}

export function routeSummary(parts: Part[], en = false): string | null {
  const rides = parts.filter(p => p.mode === 'transit').length;
  if (!rides) return null;
  const walking = parts.filter(p => p.mode === 'walk');
  const walk = walking.every(p => p.seconds != null) ? walking.reduce((sum, p) => sum + (p.seconds ?? 0), 0) : null;
  const transfers = rides - 1;
  return en
    ? `${rides} ride${rides > 1 ? 's' : ''}, ${transfers === 0 ? 'no transfer' : `${transfers} transfer${transfers > 1 ? 's' : ''}`}, walking ${walk == null ? 'time unknown' : minutes(walk, en)}`
    : `乘车 ${rides} 程，${transfers === 0 ? '无需换乘' : `换乘 ${transfers} 次`}，步行合计${walk == null ? '时长未知' : minutes(walk, en)}`;
}
