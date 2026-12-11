"""Host-generated partial delivery: no invented model answer or unsupported facts."""
from ..domain.requirements.understanding import UnderstandingItem
from .contracts import AgentReply


MESSAGES={
    'paid_paused':'付费服务已暂停。',
    'site_budget':'网站的 AI 预算暂时不足。',
    'model_not_configured':'顾问模型尚未配置，本地市场与需求页面仍可使用。',
    'model_timeout':'这次等待模型回复超时了。',
    'model_quota_or_rate_limit':'模型服务暂时受额度或频率限制。',
    'model_authentication_failed':'模型服务配置需要维护者检查。',
    'trace_unavailable':'本轮运行记录暂时无法保存。',
}


def search_summary(evidence,english):
    """Fixed text from the latest successful live listing search packet; None when there is none."""
    payloads=[packet.get('payload') or {} for packet in evidence.values()
              if packet.get('tool_name')=='search_listing_pages' and packet.get('execution_status','success')=='success']
    payloads=[payload for payload in payloads if isinstance(payload,dict) and payload.get('leads')]
    if not payloads:
        return None
    payload=payloads[-1]
    count,groups=len(payload['leads']),payload.get('fit_summary') or {}
    areas=(payload.get('coverage') or {}).get('areas') or [payload.get('area_id') or '']
    area=(', ' if english else '、').join(str(item) for item in areas)
    if english:
        text=f'The live search for {area} found {count} current listing(s); they are shown as cards below. '
        if groups:
            text+=(f"By your confirmed conditions: {groups.get('recommended',0)} recommended, "
                   f"{groups.get('near_budget',0)} slightly over budget, {groups.get('needs_check',0)} need checking. ")
        return text+'Prices and availability are as stated on each listing page; unstated fees stay unknown.'
    text=f'本次联网搜索在 {area} 找到 {count} 套在租房源，见下方卡片。'
    if groups:
        text+=(f"按已确认条件：推荐 {groups.get('recommended',0)} 套，略超预算 {groups.get('near_budget',0)} 套，"
               f"待核实 {groups.get('needs_check',0)} 套。")
    return text+'价格和可租状态以各发布页面为准，页面未写明的费用保持未知。'


def recover(reason,evidence,proposals,segments,*,english=False):
    unique={(item.source_ref,item.field,item.interpretation):item for proposal in proposals for item in proposal.understanding}
    items=list(unique.values())[-32:]
    covered={item.source_ref for item in items}
    found=search_summary(evidence,english)
    for segment in segments:
        if segment['source_ref'] not in covered:
            # A failed turn never invents a clarification question: the user's message is kept as
            # context (no requirement change) and they can simply send it again.
            items.append(UnderstandingItem(source_ref=segment['source_ref'],field=None,status='context',
                interpretation=segment['text'],question=None))
    useful=[key for key,packet in evidence.items() if packet['tool_name'] not in ('propose_requirement_update','get_requirements')]
    if found:
        # The live search succeeded but no model answer followed (deadline, timeout, ...): deliver
        # its host-reviewed listing cards with a fixed summary instead of losing a paid search.
        return AgentReply(disposition='partial',answer=found,evidence_refs=useful,candidate_ids=[],
            questions=list(dict.fromkeys(item.question for item in items if item.status=='unresolved' and item.question))[:2],
            understanding=items,remaining_work=['The advisor did not finish its written comparison; the listing cards below are the search result.' if english
                                                else '顾问未能写完文字比较；下方房源卡片即为本次搜索结果。'])
    if english:
        text={'site_budget':'The site AI budget has been reached. ',
              'paid_paused':'Paid services are temporarily paused. '}.get(reason, '')
        text+='I have kept your message and the draft requirements below. '
        text+=('Some local evidence was retrieved, but the comparison is not complete. ' if useful else 'The analysis is not complete yet. ')
        text+='No proposed changes were applied. There will be no automatic paid retry.'
    else:
        text=MESSAGES.get(reason,'本轮已停止继续查询，先交付目前的进展。')
        text+=('已取得部分本地证据，但尚未完成完整比较。' if useful else '你的原始要求已保留在下方，尚未完成的理解需要进一步核对。')
        if proposals:text+='已整理出待确认的需求修改，尚未应用。'
        text+='不会自动重试付费请求。'
    return AgentReply(disposition='partial',answer=text,evidence_refs=useful,candidate_ids=[],
        questions=list(dict.fromkeys(item.question for item in items if item.status=='unresolved' and item.question))[:2],
        understanding=items,remaining_work=['The analysis is incomplete.' if english else '尚未完成全部分析；请先核对需求卡片和待澄清事项。'])
