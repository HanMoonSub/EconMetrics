"""Independently check September metric arithmetic and saved pipeline outputs."""
import csv
import hashlib
import json
import math
from pathlib import Path
import unittest

import numpy as np

from asof_reference_features import asof_features
from diagnose_reviewed_candidate import ROOT, PLAN, REPORT, OUTPUT, MODES, price_free_queries, verify_plan, write_new
from reviewed_candidate import load_candidate
from trade_snapshot_store import now_seoul


def direct_metrics(actual, predicted):
    errors = [abs(a-p) for a,p in zip(actual, predicted)]
    within = sum(e/a <= .1 for e,a in zip(errors,actual))
    mean = sum(actual)/len(actual)
    denominator = sum((a-mean)**2 for a in actual)
    return {'rows': len(actual), 'mae_manwon': sum(errors)/len(errors),
        'rmse_manwon': math.sqrt(sum(e*e for e in errors)/len(errors)),
        'r2': 1-sum(e*e for e in errors)/denominator if denominator else None,
        'within_10_percent_count': within, 'within_10_percent_rate': within/len(actual)}


def run(root=ROOT):
    root=Path(root).resolve(); plan=verify_plan(root)
    report=json.loads((root/REPORT/'validation.json').read_text())
    if report['plan_sha256'] != hashlib.sha256((root/PLAN).read_bytes()).hexdigest():
        raise ValueError('Diagnostic report binding changed')
    candidate,_=load_candidate(plan['candidate_bundle_sha256'],root)
    training,_=candidate.data.offline_training_inputs()
    references=candidate.data.frame(candidate.data._reference)
    targets=references.loc[references.contract_date.ge('2026-09-01') & references.contract_date.lt('2026-10-01')].reset_index(drop=True)
    metrics_checked, pipeline_rows, own_stats = 0, 0, 0
    for mode in MODES:
        with (root/OUTPUT/(mode+'_predictions.csv')).open() as stream: rows=list(csv.DictReader(stream))
        if len(rows)!=270 or [r['source_csv_row'] for r in rows] != targets.source_csv_row.tolist():
            raise ValueError('Local evidence cohort mismatch')
        if any(float(row['price_manwon']) != float(targets.iloc[i].price_manwon) for i,row in enumerate(rows)):
            raise ValueError('Local target evidence changed')
        masks={'all_admitted_rows_diagnostic_only': list(range(len(rows))),
               'paired_supported_rows': [i for i,r in enumerate(rows) if int(float(r['own_trade_rows']))>=3]}
        for scope,indices in masks.items():
            for name in ['reviewed_candidate','serving_baseline','same_training_baseline']:
                values=direct_metrics([float(rows[i]['price_manwon']) for i in indices], [float(rows[i][name]) for i in indices])
                expected=report['modes'][mode][scope][name]
                for key,value in values.items():
                    if value is None:
                        if expected[key] is not None: raise ValueError('Undefined R2 mismatch')
                    elif not math.isclose(value,expected[key],rel_tol=1e-12,abs_tol=1e-8):
                        raise ValueError('Independent metric arithmetic mismatch')
                    metrics_checked+=1
        chosen=sorted(set(masks['paired_supported_rows'][:16]+[i for i in range(len(rows)) if i not in masks['paired_supported_rows']][:16]))
        part=targets.loc[chosen]
        query=price_free_queries(training,part,candidate.plan['model'],mode)
        features,_=asof_features(training,query,candidate.plan['model'],mode)
        own=features.hist_complex_count.ge(3)&features.hist_complex_ppsm_median.gt(0)
        for key,mask,use_own in [('warm_model',own,True),('cold_model',~own,False)]:
            if not mask.any(): continue
            frame=features.loc[mask].copy()
            anchor=frame.hist_complex_ppsm_median if use_own else frame.peer_anchor_ppsm.fillna(candidate.bundle['fallback_ppsm'])
            frame['model_anchor_ppsm']=anchor; frame['model_has_own_history']=(frame.hist_complex_count.ge(3)&frame.hist_complex_ppsm_median.gt(0)).astype(int)
            model=candidate.bundle[key]
            predicted=model.predict(frame[list(model.feature_names_in_)])*(frame.area*anchor).to_numpy()
            for index,value in zip(frame.index,predicted):
                if not math.isclose(value,float(rows[index]['reviewed_candidate']),rel_tol=1e-12,abs_tol=1e-8):
                    raise ValueError('Independent saved-pipeline reconstruction differs')
                pipeline_rows+=1
        for index,row in features.iterrows():
            day=row.contract_date
            # Independent date/median oracle, without PastTradeIndex.
            pool=training.loc[training.aptSeq.eq(row.aptSeq)&training.contract_date.ge(day-np.timedelta64(365,'D'))
                &training.contract_date.lt(day-np.timedelta64(30,'D'))]
            if mode=='monthly_mature':
                pool=pool.loc[(pool.contract_date.dt.to_period('M').dt.to_timestamp('M')+np.timedelta64(31,'D')).le(day)]
            if len(pool)!=int(row.hist_complex_count): raise ValueError('Independent own history count differs')
            if len(pool)>=candidate.plan['model']['history_features']['minimum_complex_trades']:
                if not math.isclose(float(np.median(pool.price_manwon/pool.area)),float(row.hist_complex_ppsm_median),rel_tol=1e-12):
                    raise ValueError('Independent own median differs')
            elif not np.isnan(row.hist_complex_ppsm_median):
                raise ValueError('Unsupported own median must remain missing')
            own_stats+=2
    for name,expected in plan['protected_files_sha256'].items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest()!=expected: raise ValueError('Prior artifact changed')
    suite=unittest.defaultTestLoader.loadTestsFromName('test_reviewed_diagnostic')
    result=unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful(): raise ValueError('Diagnostic tests failed')
    validation={'checked_at':now_seoul().isoformat(),'independent_metric_fields_checked':metrics_checked,
        'independent_saved_pipeline_rows_checked':pipeline_rows,'independent_history_statistics_checked':own_stats,
        'unit_tests_passed':result.testsRun,'protected_files_checked':len(plan['protected_files_sha256']),
        'no_october_targets_read':True,'candidate_retrained':False,'serving_enabled':False,
        'unseen_final_test':False,'final_evaluation_complete':False}
    write_new(root,REPORT+'/independent_checks.json',validation)
    print(json.dumps(validation))
    return validation


if __name__=='__main__': run()
