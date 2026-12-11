"""Streamed progress text. Progress lines are interface text, and the product's interface
language is English (user decision 2026-11-26); the advisor's replies still follow the user's
language. The Chinese strings stay for a future Chinese interface. Stage codes stay language-neutral."""
import re

INTERFACE_CHINESE = False

MESSAGES = {
    'accepted': ('请求已接收，正在准备…', 'Got it, getting ready…'),
    'preparing': ('正在整理当前项目与需求…', 'Reviewing your project and requirements…'),
    'thinking': ('正在理解你的意思…', 'Reading your message…'),
    'continuing': ('正在决定下一步查什么…', 'Deciding what to check next…'),
    'writing': ('正在写回复…', 'Writing the reply…'),
    'place_retry': ('地图服务商繁忙，我会继续盯着并重试…', 'The map provider is busy. I am keeping an eye on it and retrying…'),
    'draft_validation': ('正在核对需求草稿，尚未修改正式需求…', 'Checking the suggested changes; nothing is saved yet…'),
    'state_unavailable': ('任务状态暂时不可读取，请稍后查看保存记录；不会自动重试。',
                          'The task status is unavailable right now. Check the saved result later; nothing is retried automatically.'),
    'stopped': ('任务已停止，请稍后读取保存状态。', 'The task stopped. Check the saved result later.'),
}


# What each tool is doing, in plain words: (started zh, started en, finished zh, finished en).
TOOLS = {
    'travel_find_destination': ('正在确认位置…', 'Confirming the location…', '找到地点了，正在整理…', 'Found it, putting it together…'),
    'query_market_comparison': ('正在比较各区域租金…', 'Comparing rents across areas…', '租金数据拿到了，正在整理…', 'Got the rents, putting it together…'),
    'get_market_evidence': ('正在查这个区域的租金数据…', 'Looking up rent data for the area…', '租金数据拿到了，正在整理…', 'Got the rent data, putting it together…'),
    'get_market_evidence_batch': ('正在查几个区域的租金数据…', 'Looking up rent data for a few areas…', '租金数据拿到了，正在整理…', 'Got the rent data, putting it together…'),
    'compare_living_options': ('正在比较自己住和合租的花费…', 'Comparing living alone with sharing…', '比较好了，正在整理…', 'Comparison ready, putting it together…'),
    'compare_homes': ('正在核对影响选择的差异…', 'Checking what changes the choice…', '正在整理取舍…', 'Weighing the differences…'),
    'listing_commute': ('正在计算这套房的通勤…', 'Working out the commute for this place…', '通勤算好了，正在整理…', 'Commute ready, putting it together…'),
    'query_commutes': ('正在计算通勤时间…', 'Working out commute times…', '通勤时间算好了，正在整理…', 'Commute times ready, putting it together…'),
    'resolve_destination': ('正在确认位置…', 'Confirming the location…', '找到地点了，正在整理…', 'Found it, putting it together…'),
    'query_candidate_inventory': ('正在按你的条件筛选房源…', 'Filtering listings by your requirements…', '筛选好了，正在整理…', 'Filtered, putting it together…'),
    'get_candidate_page': ('正在看更多房源…', 'Looking at more listings…', '拿到更多房源了，正在整理…', 'Got more listings, putting it together…'),
    'request_recommendations': ('正在逐条核对你的条件…', 'Checking listings against your requirements…', '核对好了，正在整理推荐…', 'Checked, putting recommendations together…'),
    'compare_candidates': ('正在比较这几套房…', 'Comparing these places…', '比较好了，正在整理…', 'Comparison ready, putting it together…'),
    'start_listing_search': ('开始找房…', 'Starting the listing search…', '开始了，正在搜索…', 'Started, searching now…'),
    'search_listing_pages': ('正在网上找在租房源…', 'Searching the web for current listings…', '搜到了，正在核对链接和价格…', 'Found some, checking links and prices…'),
    'read_listing_page': ('正在查看房源页面…', 'Reading the listing page…', '页面看完了，正在整理…', 'Read it, putting it together…'),
    'query_listing_feed': ('正在查房源列表…', 'Checking the listing feed…', '列表拿到了，正在整理…', 'Got the list, putting it together…'),
    'propose_requirement_update': ('正在整理你的新条件…', 'Noting your new requirements…', '整理好了，等你确认…', 'Noted, waiting for your confirmation…'),
    'get_requirements': ('正在看你现在的条件…', 'Reviewing your current requirements…', '条件看过了…', 'Reviewed your requirements…'),
}
GENERIC_TOOL = ('正在查资料…', 'Looking things up…', '查到了，正在整理…', 'Got it, putting it together…')


def tool_progress(name, finished, chinese):
    chinese = chinese and INTERFACE_CHINESE
    zh_start, en_start, zh_done, en_done = TOOLS.get(name, GENERIC_TOOL)
    if finished:
        return zh_done if chinese else en_done
    return zh_start if chinese else en_start


def is_chinese(text):
    return bool(re.search(r'[㐀-鿿]', text or ''))


def progress(key, chinese):
    chinese = chinese and INTERFACE_CHINESE
    zh, en = MESSAGES[key]
    return zh if chinese else en
