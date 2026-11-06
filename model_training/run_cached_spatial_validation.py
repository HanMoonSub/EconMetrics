"""Equivalent validation execution with publication calendars computed once per query batch.

Original source files and sealed plans remain unchanged. The new execution plan
pins this entry point as well as the original implementation and protocol.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from asof_reference_features import available_on
import validate_spatial_models as validation
from compare_spatial_models import load_spatial, write_private
from prepare_location_data import private_location_path
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256

IMPLEMENTATION='model_training/run_cached_spatial_validation.py'


def cached_road_queries(training, targets, model, mode):
    queries=targets.drop(columns='price_manwon').copy()
    publication=available_on(training,mode)
    config=model['history_features']
    for day, group in queries.groupby('contract_date',sort=False):
        pool=training.loc[publication.le(day)
            & training.contract_date.ge(day-pd.Timedelta(days=config['lookback_days']))
            & training.contract_date.lt(day-pd.Timedelta(days=config['minimum_age_days']))]
        def unique_code(values):
            codes=set(values)-{''}
            return next(iter(codes)) if len(codes)==1 else ''
        codes=pool.groupby('aptSeq',sort=False).public_road_code.agg(unique_code)
        queries.loc[group.index,'public_road_code']=group.aptSeq.map(codes).fillna('')
    return queries


def activate_engine():
    # Explicit dependency binding: only equivalent road lookup is replaced.
    # Date guards, partitions, features, weights, metrics and adoption rules are unchanged.
    validation.past_road_queries=cached_road_queries
    import spatial_followup
    spatial_followup.past_road_queries=cached_road_queries
    return spatial_followup


def clone_plan(previous, folder, root=validation.ROOT):
    original=validation.verify_plan(previous,root)
    _,metadata=load_spatial(Path(original['spatial_csv']),Path(original['source_manifest']))
    folder=private_location_path(folder,metadata)
    if any((previous/f'fold-{i}/validation.json').exists() for i in range(3)):
        raise ValueError('This execution revision is only for an attempt stopped before scoring')
    folder.mkdir(mode=0o700,exist_ok=False)
    plan={**original,'study_id':original['study_id']+'-cached-v1',
          'recorded_at':now_seoul().isoformat(),'previous_plan_sha256':sha256(previous/'plan.json'),
          'entrypoint':IMPLEMENTATION,'execution_revision':'Equivalent publication-calendar cache; no settings or score-based selection changes.',
          'code_sha256':{**original['code_sha256'],IMPLEMENTATION:sha256(root/IMPLEMENTATION)}}
    write_private(folder/'plan.json',plan)
    write_private(folder/'plan_lock.json',{'plan_sha256':sha256(folder/'plan.json'),
                                         'recorded_before_fitting_or_scoring':True})
    return {'study_id':plan['study_id'],'plan_recorded':True}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['clone-plan','fold','september','summarize'])
    parser.add_argument('--folder',type=Path,required=True)
    parser.add_argument('--previous',type=Path);parser.add_argument('--fold',type=int)
    args=parser.parse_args();followup=activate_engine()
    try:
        if args.command=='clone-plan': result=clone_plan(args.previous,args.folder)
        else:
            plan=validation.verify_plan(args.folder)
            if plan.get('entrypoint')!=IMPLEMENTATION:raise ValueError('Pinned cached execution plan required')
            if args.command=='fold':result=validation.run_fold(args.folder,args.fold)
            elif args.command=='september':result=followup.september(args.folder)
            else:result=validation.summarize(args.folder)
        print(json.dumps(result,allow_nan=False))
    except (ValueError,OSError,KeyError,TypeError):parser.exit(1,'Cached validation stopped; private details withheld.\n')
