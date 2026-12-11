"""Validate public statistical cells, retain missingness, quarantine bad identities."""
from datetime import date
import json
import math


def validate_cells(frame, metric, layout, reject_file=None):
    import pandas as pd
    rejected = []; kept = []; seen = {}; conflicts = set(); identical = 0
    for idx, row in frame.iterrows():
        key = tuple('' if pd.isna(row[k]) else str(row[k]).strip() for k in ['areaType','Borough','areaName','period_start'])
        raw = None if pd.isna(row['raw']) else str(row['raw']).strip()
        reason = None
        if not key[0] or not key[2]: reason = 'missing_area_identity'
        try: date.fromisoformat(key[3] + '-01')
        except ValueError: reason = 'invalid_period'
        if raw not in (None, '', '-', '--', 'NA', 'N/A'):
            try:
                value = float(raw.replace(',', ''))
                if not math.isfinite(value) or value < 0 or (metric == 'medianAskingRent' and value <= 0) or (metric == 'rentalInventory' and not value.is_integer()):
                    reason = 'invalid_numeric_value'
            except ValueError: reason = 'invalid_numeric_value'
        def rejection(index, source_raw, why):
            rejected.append({'source_id':'streeteasy','zip_member':metric+'_'+layout+'.zip',
                             'csv_member':metric+'_'+layout+'.csv','data_row_1_based':int(frame.loc[index,'_source_row']),
                             'identity':list(key),'layout':layout,'metric':metric,'raw_value':source_raw,'reason':why})
        if reason:
            rejection(idx,raw,reason); continue
        if key in seen:
            prev_idx, prev_raw = seen[key]
            if raw == prev_raw: identical += 1; continue
            if key not in conflicts: rejection(prev_idx,prev_raw,'conflicting_duplicate')
            rejection(idx,raw,'conflicting_duplicate'); conflicts.add(key); continue
        seen[key]=(idx,raw);kept.append((idx,key))
    selected=[idx for idx,key in kept if key not in conflicts]
    if reject_file:
        with reject_file.open('a',encoding='utf-8') as f:
            for r in rejected: f.write(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n')
    return frame.loc[selected].copy(), len(rejected), identical
