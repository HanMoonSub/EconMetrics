"""Direct private forecast reconstruction and paired rolling-result checks."""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from compare_spatial_models import (VARIANTS, WARM_NUMERIC, attach_spatial, checked_metrics,
    common_support, load_spatial, write_private)
from frozen_candidate import feature_frame
from prospective_study import cohort, selected_reference, verify_forecasts
from reviewed_candidate import load_candidate
from spatial_followup import FORWARD_MODELS, initial_models, verify_forward
from trade_snapshot_store import now_seoul
from validate_spatial_models import MODES, ROOT, verify_plan
from versioned_model_data import sha256


def audit_forward(folder, root=ROOT):
    p = verify_plan(folder, root); plan, seal, events = verify_forward(folder, root)
    previous, old_seal, old_events = verify_forecasts(root)
    reference, policy, items = selected_reference(root, previous)
    reference = reference.loc[reference.contract_date.ge(plan['reference_start_inclusive'])
                              & reference.contract_date.lt(plan['reference_end_exclusive'])].copy()
    requests = [{k:v for k,v in event['request'].items() if k != 'as_of_date'} for event in events]
    if requests != cohort(reference): raise ValueError('Forward registration omitted or changed past configurations')
    index, _ = load_spatial(Path(p['spatial_csv']), Path(p['source_manifest']))
    artifact = initial_models(p); candidate, _ = load_candidate(p['current_model_sha256'], root)
    if sha256(root / 'backend/model.pkl') != previous['inputs_sha256']['backend/model.pkl']:
        raise ValueError('Legacy model digest differs')
    legacy = joblib.load(root / 'backend/model.pkl'); legacy.set_params(n_jobs=1)
    queries, expected_reasons = [], []
    for i, event in enumerate(events):
        request = event['request']; item = items[request['apartment_id']]
        own = reference.loc[reference.aptSeq.eq(request['apartment_id'])]
        reasons = []
        if item['selection_status'] != 'selectable' or request['apartment_id'] in policy['scope']['known_conflict_ids']:
            reasons.append('identity_review_required')
        if request['built_year'] != item['built_year']: reasons.append('reported_year_mismatch')
        for name, bounds in policy['scope']['feature_bounds'].items():
            if not bounds['min'] <= request[name] <= bounds['max']: reasons.append('outside_supported_range')
        if len(own) < 3: reasons.append('insufficient_own_history')
        codes = set(own.public_road_code) - {''}
        queries.append({'source_csv_row':f'independent-spatial-forward-{i}',
            'aptSeq':request['apartment_id'],'sggCd':'43113','dong_code':item['dong_code'],
            'public_road_code':next(iter(codes)) if len(codes)==1 else '',
            'contract_date':pd.Timestamp(plan['forecast_date']),
            **{k:request[k] for k in ('area','floor','built_year')}})
        expected_reasons.append(reasons)
    features = attach_spatial(feature_frame(reference,pd.DataFrame(queries),artifact['protocol']),index)
    supported = common_support(features)
    keep = []
    for i, event in enumerate(events):
        reasons = expected_reasons[i]
        if not reasons and not supported.iloc[i]: reasons.append('spatial_features_unavailable_or_insufficient_history')
        if reasons != event['blocking_reasons']: raise ValueError('Forward exclusions do not reproduce')
        if not reasons: keep.append(i)
    held = features.iloc[keep].copy()
    # Independently reconstruct the anchor from eligible source prices for every saved request.
    anchors = []
    for pos in keep:
        request = events[pos]['request']; own = reference.loc[reference.aptSeq.eq(request['apartment_id'])]
        unit = float(np.median(own.price_manwon.to_numpy()/own.area.to_numpy()))
        if len(own) != events[pos]['own_reference_rows']:
            raise ValueError('Forward own-history denominator changed')
        anchors.append(unit*request['area'])
    anchor = np.asarray(anchors)
    held['model_anchor_ppsm'] = held.hist_complex_ppsm_median
    held['model_has_own_history'] = 1
    prices = {name:item['model'].predict(held[item['numeric']+['dong_code']])*anchor
              for name,item in artifact['models'].items()}
    prices.update(current_model=candidate.bundle['warm_model'].predict(held[WARM_NUMERIC+['dong_code']])*anchor,
                  legacy_three_input=legacy.predict(held[['area','floor','built_year']]),past_unit_median=anchor)
    if any(not np.allclose(value,[events[i]['predictions_manwon'][name] for i in keep],rtol=0,atol=1e-8)
           for name,value in prices.items()):
        raise ValueError('Direct forward pipeline reconstruction differs')
    if old_seal['forecasts_sha256'] != plan['original_forecasts_sha256']:
        raise ValueError('Original forward ledger changed')
    result = {'checked_at':now_seoul().isoformat(),'all_comparisons_match':True,
              'registered_configurations_checked':len(events),'supported_configurations_checked':len(keep),
              'blocked_configurations_checked':len(events)-len(keep),
              'direct_price_reconstructions':len(keep)*len(FORWARD_MODELS),
              'original_forecasts_preserved':len(old_events),'future_outcomes_opened':False,
              'new_accuracy_metrics_computed':False,'models_retrained':False}
    write_private(folder/'forward/independent_checks.json',result)
    return result


def audit_rolling(folder, root=ROOT):
    p = verify_plan(folder,root)
    result_path = folder/'validation.json'; result=json.loads(result_path.read_text())
    if json.loads((folder/'COMMITTED.json').read_text()) != {'validation_sha256':sha256(result_path)}:
        raise ValueError('Rolling summary is incomplete')
    candidate,_=load_candidate(p['current_model_sha256'],root)
    data,_=candidate.data.offline_training_inputs(); data=data.set_index('source_csv_row',drop=False)
    total,trees,parts=0,0,[]
    for i, reported in enumerate(result['folds']):
        path=folder/f'fold-{i}'
        if (sha256(path/'predictions.csv') != reported['predictions_sha256']
                or sha256(path/'models.joblib') != reported['model_sha256']
                or json.loads((path/'COMMITTED.json').read_text()) != {'validation_sha256':sha256(path/'validation.json')}):
            raise ValueError('Fold artifacts changed')
        rows=pd.read_csv(path/'predictions.csv',dtype={'source_csv_row':str},float_precision='round_trip')
        same_ids=None
        for mode in MODES:
            part=rows.loc[rows.reference_mode.eq(mode)]
            if part.source_csv_row.duplicated().any(): raise ValueError('Repeated validation target')
            truth=data.loc[part.source_csv_row]
            if (part.source_csv_row.tolist()!=same_ids and same_ids is not None
                    or not np.array_equal(part.price_manwon,truth.price_manwon)
                    or not truth.contract_date.ge(reported['start_inclusive']).all()
                    or not truth.contract_date.lt(reported['end_exclusive']).all()):
                raise ValueError('Target membership, price or chronology differs')
            same_ids=part.source_csv_row.tolist()
            for name in VARIANTS:
                if checked_metrics(part.price_manwon,part[name]) != reported['scores'][mode][name]:
                    raise ValueError('Fold metrics do not reproduce')
            if mode==MODES[0]: total+=len(part)
        models=joblib.load(path/'models.joblib')
        for name,item in models.items():
            if item['numeric'] != WARM_NUMERIC+VARIANTS[name]: raise ValueError('Unexpected feature family')
            forest=item['model']['forest']
            if (len(forest.estimators_) != p['protocol']['forest']['n_estimators']
                    or any(len(indices)!=reported['common_training_rows'] for indices in forest.estimators_samples_)):
                raise ValueError('Forest training denominator differs')
            trees+=len(forest.estimators_)
        parts.append(rows)
    all_rows=pd.concat(parts,ignore_index=True)
    for mode in MODES:
        rows=all_rows.loc[all_rows.reference_mode.eq(mode)]
        if rows.source_csv_row.duplicated().any(): raise ValueError('Fold target periods overlap')
        for name in VARIANTS:
            if checked_metrics(rows.price_manwon,rows[name]) != result['pooled'][mode][name]:
                raise ValueError('Pooled metrics do not reproduce')
    _,seal,events=verify_forecasts(root)
    if seal['forecasts_sha256']!=p['original_forecasts_sha256']: raise ValueError('Original forecasts changed')
    checked={'checked_at':now_seoul().isoformat(),'all_comparisons_match':True,
             'unique_paired_targets_checked':total,'folds_checked':len(parts),
             'reference_modes_checked':len(MODES),'fitted_tree_sample_counts_checked':trees,
             'original_forecasts_preserved':len(events),'future_outcomes_opened':False,
             'models_retrained':False}
    write_private(folder/'independent_checks.json',checked)
    return checked


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['forward','rolling']);parser.add_argument('--folder',type=Path,required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(audit_forward(args.folder) if args.command=='forward' else audit_rolling(args.folder)))
    except (ValueError,OSError,KeyError,TypeError): parser.exit(1,'Spatial follow-up audit stopped; private details withheld.\n')
