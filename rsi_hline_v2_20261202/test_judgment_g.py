import itertools
import math
from fractions import Fraction
import pytest
from . import judgment as j, plan
from .conftest import SELECTED


@pytest.fixture
def three(monkeypatch):
    n,s,_=plan.CANDIDATES[-1]
    plan.configure([*SELECTED,dict(task=n,short=s,effort='medium')])
    monkeypatch.setitem(j.RULE,'time_draws',1000)
    monkeypatch.setitem(j.RULE,'ci_draws',100)
    yield plan.DRIVE_ORDER
    plan.configure(SELECTED)


def peer(arm,score):
    return dict(arm=j.ARMS[arm],score=score,second_score=score,remaining_seconds=arm+1)


def test_three_configuration_exact_against_independent_enumeration(three):
    clusters={three[0]:[[peer(0,1),peer(1,0),peer(1,1)],[peer(0,0)]],
              three[1]:[[peer(0,1),peer(0,0),peer(1,1)]],
              three[2]:[[peer(0,1),peer(1,0)],[peer(1,1)]]}
    worlds=[]
    for gs in clusters.values():
        nd=sum(p['arm']==j.ARMS[0] for g in gs for p in g)
        nw=sum(map(len,gs))-nd
        total=sum(p['score'] for g in gs for p in g)
        options=[[sum(p['score'] for p in subset) for subset in itertools.combinations(
            g,sum(p['arm']==j.ARMS[0] for p in g))] for g in gs]
        worlds.append([Fraction(sum(combo),nd)-Fraction(total-sum(combo),nw) for combo in itertools.product(*options)])
    for k in (2,3):
        result=j.correct(dict(list(clusters.items())[:k]))
        combos=list(itertools.product(*worlds[:k]))
        target=Fraction(result['statistic_fraction'])
        assert Fraction(result['exact_p'])==Fraction(sum(sum(v)/k>=target for v in combos),len(combos))
    assert j.exact_tail({Fraction(1,2):1,Fraction(1,2)-Fraction(1,10**14):1}, Fraction(1,2))==Fraction(1,2)


def test_endpoint_inclusion_and_missing_direction(three):
    good=[[peer(0,int(i<6)),peer(1,int(i<4))] for i in range(10)]
    bad=[[peer(0,0),peer(0,0),peer(1,int(i<4)),peer(1,int(i<4))] for i in range(5)]
    cs=dict(zip(three,[good,good,bad]))
    units=dict.fromkeys(three,'complete')
    result=j.judge(cs,'score',[],units)
    sc=result['correctness']
    assert sc['main']['effect']==pytest.approx(.20)
    assert result['per_configuration'][three[2]]['correct']['effect']==pytest.approx(-.8)
    assert sc['included']==list(three[:2]) and sc['excluded'][three[2]]['two_arm_groups']==5
    assert result['time']['included']==sc['included']
    for key in ('main','best','worst'):
        assert list(sc[key]['per_cell'])==list(three[:2]) and sc[key]['ci95']
    copy=[list(map(dict,g)) for g in good]
    copy[0][0]['score']=None
    cs[three[0]]=copy
    sc=j.judge(cs,'score',[],units)['correctness']
    assert sc['included']==list(three[:2]) and sc['main']['per_cell'][three[0]]['deliver_n']==9
    text=j.reading_text(result,dict(M=5,K=3),units)
    assert '从 5 个筛查点里选出的 3 个配置' in text and '这一项纳入的 2 个配置' in text


def test_unit_exclusions_and_missing_data(three):
    group=[peer(0,1),peer(1,0)]
    clusters=dict.fromkeys(three,[group]*12)
    units=dict.fromkeys(three,'complete')
    units[three[-1]]='unit_incomplete'
    bad=[dict(cell=three[-1],group=str(i),reasons=['not started']) for i in range(4)]
    result=j.judge(clusters,'score',bad,units)
    assert result['reading']['round']=='judged' and result['correctness']['included']==list(three[:2])
    text=j.reading_text(result,dict(M=7,K=3),units)
    assert text.startswith(three[-1]+' 单元坏了 4 个组，没有纳入')
    units[three[0]]='not_started'
    result=j.judge(clusters,'score',bad,units)
    assert result['reading']['round']=='incomplete' and not any(result['reading']['adverse'].values())
    text=j.reading_text(result,dict(M=7,K=3),units)
    assert text.startswith('判断不完整。') and j.CONTEXT not in text


def decision(p,*,enough=True,ci=(-.4,-.1),best=(-.4,.01)):
    main=dict(enough=enough,statistic=.2,exact_p=str(p),ci95=ci)
    scores=dict(main=main,worst=dict(statistic=.2),best=dict(ci95=best),exact_p=str(p),included=list(plan.DRIVE_ORDER))
    timing=dict(enough=enough,statistic=-.5,mc_p_fraction='1/25',ci95=(.4,.9),included=list(plan.DRIVE_ORDER))
    return j.readings(scores,timing)


def test_second_grade_changes_time_via_holm_and_adverse_text():
    one,two=decision(.02),decision(.08)
    j.sensitivity(one,two)
    assert one['reading']['time']=='pass' and two['reading']['time']=='fail'
    assert one['reading']['sensitive_to_grading']==dict(correct=True,time=True)
    assert not one['reading']['adverse']['correct']
    units=dict.fromkeys(plan.DRIVE_ORDER,'complete')
    text=j.reading_text(one,dict(M=4,K=2),units,two)
    assert text.count(j.SENSITIVE)==2 and '第二次评分的读法为“收尾更快没有测出来”。' in text
    assert j.BOTH_FAILED in j.reading_text(two,dict(M=4,K=2),units)
    assert decision(.99,best=(-1,-.1))['reading']['adverse']['correct']
    short=decision(.02,best=(-1,-.1),enough=False)
    assert not any(short['reading']['adverse'].values())
    assert j.reading_text(short,dict(M=4,K=2),units).count('分到送达的在途同伴，这一项人数不够，没有判。')==2


def test_no_formal_exact_text():
    s=dict(open_formal=False,limit=None,C=35,U=4,X=2,M=10,K=1)
    assert j.no_formal(s)=='按事先写死的规则，39 道 Muse 没当执行者做过的题里，环境检查不过 2 道，两遍共筛了 10 个点，只有 1 个配置入选，不够开正式轮，这一轮的问题未检验。'
    assert j.no_formal(dict(s,limit=True,P=2,Q=8,R=2))=='筛查在第 2 遍第 8 个候选时撞上上限停下；做过环境检查 35 道（不过 2 道），开始了但没做完 0 道，没轮到环境检查 4 道；已筛 10 个点、入选 1 个，另有 2 个点没筛，不够开正式轮，这一轮的问题未检验。'


def test_enough_people_but_one_arm_missing(three):
    groups = [[peer(0,None),peer(1,0)] for _ in range(12)]
    for group in groups:
        for row in group:
            row['remaining_seconds'] = 1
    units = dict.fromkeys(three, 'complete')
    result = j.judge(dict.fromkeys(three,groups), 'score', [], units)
    assert result['reading']['correct'] == 'unavailable' and result['holm_p']['correct']=='1'
    words = j.reading_text(result,dict(M=7,K=3),units)
    assert '这一项无法估计（纳入配置至少一边没有已知分数），没有判。' in words and j.BOTH_FAILED not in words


def test_unknown_time_uses_same_draws_and_can_remove_confirmation(three):
    units=dict.fromkeys(three,'complete')
    groups=[[dict(peer(0,1), unknown_request=True, start_epoch=0, ready_epoch=2),peer(1,1)] for _ in range(12)]
    result=j.judge(dict.fromkeys(three,groups),'score',[],units)
    assert result['time']['seed']==result['time']['worst']['seed']==2026120262
    assert result['time']['p']<.025 and result['time']['worst']['p']>.9
    assert result['reading']['time']=='depends_on_unknown'
    words=j.reading_text(result,dict(M=7,K=3),units)
    assert '收尾更快取决于未知中断，没有确认。' in words and j.BOTH_FAILED not in words
    for group in groups:
        group[0]['unknown_request']=False
        group[1]['unknown_request']=True
    robust=j.judge(dict.fromkeys(three,groups),'score',[],units)
    assert robust['time']['worst']['p']==robust['time']['p'] and robust['reading']['time']=='pass'


@pytest.mark.parametrize('planned', [5, -3])
def test_worst_time_preserves_observed_overrun(three, planned):
    groups = {}
    for cell in three:
        late = dict(peer(0, 1), unknown_request=True, remaining_seconds=110,
                    start_epoch=0, ready_epoch=plan.POINTS[cell]['seconds'] - planned)
        groups[cell] = [[late, dict(peer(1, 0), remaining_seconds=100)] for _ in range(12)]
    result = j.judge(groups, 'score', [], dict.fromkeys(three, 'complete'))
    assert result['time']['worst']['effect'] == pytest.approx(1.1)
