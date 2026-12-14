"""Evidence-only diagnostics. Controller events are observations, never causal labels."""
from collections import Counter

OPTIONS = {
    "recovery": "启用失败恢复策略，与基础抓取对照",
    "low_release": "降低释放高度，从 13 cm 调至 10 cm，检查两箱外件数",
    "firm": "初始夹持力从 24 N 调至 32 N，检查滑落和到箱数",
    "settle": "稳定等待时间从 0.1 秒延至 0.3 秒，检查源箱残留",
    "force_limited": "改用限力控制，比较抬起率、压缩率和峰值力",
    "gentle": "限力系数从 6 调至 4，检查压缩率与抬起结果",
}
OUTCOMES = {"slip":"滑落信号","collision":"接触异常","empty":"空抓","drop_transit":"运输中失持",
            "success":"控制器判成功","released":"执行释放"}
ZONES = {"source":"源箱","target":"目标箱","outside":"两箱外"}


def candidate(t):
    r,method=t['result'],t['method']
    if r.get('diverged'):
        return None
    if method=='position':
        return 'force_limited'
    if method=='force_limited' and r['lifted']:
        return 'gentle'
    if method=='baseline' and r['start_ids']:
        return 'recovery'
    if method!='recovery' or not r['start_ids'] or t['ok']:
        return None
    if r['outside_ids']:
        return 'low_release'
    if r['stop_reason']=='bin reported empty':
        return 'settle'
    if r.get('slip_detections'):
        return 'firm'
    return 'settle'


def explain(t):
    r=t['result']
    facts=[]
    if 'lifted' in r:
        if r['lifted']:
            facts.append(f"已抬起，压缩率 {r['compression']:.1%}。未设置材料损伤阈值，不能判定是否损坏。")
        else:
            facts.append("未达到抬起判据，缺少有效持握宽度，不计算压缩率。")
        facts.append(f"测得峰值力 {r['peak_force']:.1f} N，尝试 {r['attempts']} 次。")
    elif r['diverged']:
        facts.append('仿真发散，本轮不用于性能比较。请先检查数值稳定性。')
    else:
        lost=set(r['outside_ids'])
        left=set(r['remaining_ids'])
        if left and r['stop_reason']=='bin reported empty':
            facts.append('控制器报告空箱，终态仍有原始物体。需检查深度图和候选抓取点。')
        if lost:
            facts.append('存在未交付物体。仅凭终态不能判断是碰出、掉落还是释放后弹出。')
        if not r.get('trace'):
            facts.append('没有逐次记录，仅能依据终态和计数判断。')
        outcomes=r.get('outcomes',{})
        if outcomes:
            facts.append('控制器记录 · '+'，'.join(f"{OUTCOMES.get(k,k)} {n} 次" for k,n in outcomes.items()))
        for ident in sorted(lost|left):
            last=next((e for e in reversed(r.get('trace',[]))
                       if any(c[0]==ident for c in e['changes'])),None)
            final_zone="source" if ident in left else "outside"
            observed=next((c[2] for c in last['changes'] if c[0]==ident),"source") if last else "source"
            if r.get('trace') and observed!=final_zone:
                facts.append(f"ID {ident} 在最后一次尝试后至终态之间从{ZONES[observed]}变为{ZONES[final_zone]}。")
            elif last:
                _,a,b=next(c for c in last['changes'] if c[0]==ident)
                facts.append(f"ID {ident} 最后一次区域变化在第 {last['attempt']} 次尝试后观测到，{ZONES[a]} → {ZONES[b]}。")
            elif r.get('trace'):
                facts.append(f"ID {ident} 在各次尝试结束时均未观测到区域变化。")
        if r.get('injected'):
            facts.append('仿真注入 · '+'，'.join(f"{k} × {v}" for k,v in r['injected'].items()))
    option=candidate(t)
    return dict(facts=facts,option=option,proposal=OPTIONS.get(option))


def compare(a,b):
    x,y=a['result'],b['result']
    if a['seed']!=b['seed'] or a.get('version')!=b.get('version') or x.get('diverged') or y.get('diverged'):
        return '种子、引擎版本不一致或仿真发散，无法比较。'
    if 'lifted' in x:
        line=f"抬起 {int(x['lifted'])} → {int(y['lifted'])}，峰值力 {x['peak_force']:.1f} → {y['peak_force']:.1f} N"
        if x['lifted'] and y['lifted']:
            line+=f"，压缩率 {x['compression']:.1%} → {y['compression']:.1%}"
            if y['compression']>x['compression'] and y['peak_force']<x['peak_force']:
                line+='。峰值力下降，但压缩率上升'
        else:
            line+='。未全部抬起，不比较压缩率'
        return line+'。'
    if not x['start_ids'] or set(x['start_ids'])!=set(y['start_ids']):
        return '起始物体集合为空或不一致，无法比较。'
    old,new=set(x['delivered_ids']),set(y['delivered_ids'])
    delta=len(new)-len(old)
    change='到箱数持平' if not delta else f"到箱数{'增加' if delta>0 else '减少'} {abs(delta)} 件"
    desc=f"{change}，交付 {len(old)} → {len(new)}，残留 {len(x['remaining_ids'])} → {len(y['remaining_ids'])}，两箱外 {len(x['outside_ids'])} → {len(y['outside_ids'])}。"
    if new-old: desc+=f" 新增到箱 ID {sorted(new-old)}。"
    if old-new: desc+=f" 不再到箱 ID {sorted(old-new)}。"
    return desc


def analyze(spec,trials):
    issues=Counter()
    signals=Counter()
    for t in trials:
        r=t['result']
        if not t['ok']:
            issues.update(t['reason'].split('、'))
            if not r.get('diverged'):
                signals.update({OUTCOMES[k]:n for k,n in r.get('outcomes',{}).items()
                                if k in ('empty','collision','slip','drop_transit')})
    paired=None
    if spec.get('comparison') and spec.get('count',1)==1 and len(trials)==2:
        paired=compare(*trials)
    return dict(total=len(trials),failed=sum(not t['ok'] for t in trials),
                issues=dict(issues.most_common()),signals=dict(signals.most_common()),comparison=paired,
                validation=validate_pairs(spec,trials) if spec.get('validation') else None)



def validate_pairs(spec,trials):
    # 只统计同种子且可比的完整配对，停止或中断时保留缺失原因。
    groups={}
    for t in trials:
        groups.setdefault(t['seed'],{}).setdefault(t['method'],[]).append(t)
    soft=spec['scene']=='soft'
    rows=[]
    counts=Counter()
    for seed in range(spec['seed'],spec['seed']+spec['count']):
        left,right=[groups.get(seed,{}).get(m,[]) for m in spec['methods']]
        row=dict(seed=seed)
        rows.append(row)
        if len(left)!=1 or len(right)!=1:
            row['reason']='记录重复' if max(len(left),len(right))>1 else '配对未完成'
            continue
        a,b=left[0],right[0]
        x,y=a['result'],b['result']
        if not a.get('version') or a['version']!=b.get('version'):
            row['reason']='引擎版本缺失或不一致'
            continue
        if x.get('diverged') or y.get('diverged'):
            row['reason']='仿真发散'
            continue
        if not soft and (not x['start_ids'] or set(x['start_ids'])!=set(y['start_ids'])):
            row['reason']='起始物体为空或不一致'
            continue
        old,new=[int(r['lifted']) if soft else len(r['delivered_ids']) for r in (x,y)]
        outcome='改善' if new>old else '退步' if new<old else '持平'
        counts[outcome]+=1
        row.update(outcome=outcome,detail=compare(a,b))
    return dict(metric='抬起结果' if soft else '到箱件数',valid=sum(counts.values()),
                counts=dict(counts),rows=rows)
