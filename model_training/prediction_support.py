"""Describe reference availability, never confidence or deployment approval.

Counts are computed by the caller from its frozen, past-only reference pool.
No files, prices, coordinates, or request-provided support assertions are read.
"""
from numbers import Integral

PEER_SCOPES = {0: 'training_fallback', 1: 'region', 2: 'broad_dong',
               3: 'similar_dong', 4: 'similar_road'}
HISTORY_GROUPS = ('zero', 'one', 'two', 'three_or_more')


def history_group(count):
    if isinstance(count, bool) or not isinstance(count, Integral) or count < 0:
        raise ValueError('History count must be a nonnegative integer')
    return HISTORY_GROUPS[min(int(count), 3)]


def describe_support(own_trade_count, peer_anchor_level):
    group = history_group(own_trade_count)
    if (isinstance(peer_anchor_level, bool) or not isinstance(peer_anchor_level, Integral)
            or peer_anchor_level not in PEER_SCOPES):
        raise ValueError('Unknown peer anchor level')
    eligible = own_trade_count >= 3
    status = ('history_available' if eligible else
              'no_recent_history' if own_trade_count == 0 else 'limited_history')
    caution = [] if eligible else [status]
    if not eligible and peer_anchor_level < 3:
        caution.append('training_fallback' if peer_anchor_level == 0 else 'broad_peer_reference')
    return {'history_group': group, 'history_status': status,
            'history_route_eligible': bool(eligible),
            'peer_scope': PEER_SCOPES[int(peer_anchor_level)], 'caution_codes': caution}
