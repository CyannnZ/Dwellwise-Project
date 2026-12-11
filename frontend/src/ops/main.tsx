import { useEffect, useState, useRef, type FormEvent } from 'react'
import './ops.css'

type Limits = {day:number; month:number; search:number; per_day:number; per_minute:number; paused:boolean; revision:number}
type WindowCost = {spent:number; held:number}
type Daily = {date:string; chat?:number; search?:number}
type Snapshot = {
  limits:Limits; day:WindowCost; month:WindowCost; search:WindowCost; daily:Daily[]
  usage: Record<'search'|'places'|'travel',{used:number;limit:number}>
  totals:{calls:number; tokens:number; accounts:number}; model:string; timestamp:number
  accounts:{account:string;turns:number;calls:number;tokens:number;spent:number}[]
}
const labels = {day:'全站 · 24 小时', month:'全站 · 每月', search:'房源搜索 · 24 小时', per_day:'每人 · 24 小时', per_minute:'每人 · 每分钟'}
const provider = {search:'联网搜索',places:'Google 地点',travel:'TravelTime'}
const usd = (n:number) => '$' + n.toFixed(n>0 && n<0.01 ? 4 : 2)
const count = (n:number) => n.toLocaleString('en-US')
const request = async <T,>(path:string,method='GET',body?:unknown):Promise<T> => {
  const res = await fetch('/api/v1/ops/'+path,{method, credentials:'same-origin', cache:'no-store',
    headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)})
  if (!res.ok) throw new Error(String(res.status))
  return res.json()
}

function Money({name,cost,limit}:{name:string;cost:WindowCost;limit:number}) {
  const remaining=Math.max(0,limit-cost.spent-cost.held)
  return <article className="money"><h3>{name}</h3>
    <strong>{usd(cost.spent)}</strong> <span>/ {usd(limit)}</span>
    <progress value={Math.min(limit,cost.spent+cost.held)} max={limit} aria-label={name}/>
    <div className="row"><span>预留 {usd(cost.held)}</span><b>剩余 {usd(remaining)}</b></div>
  </article>
}

function Trend({days}:{days:Daily[]}) {
  const peak=Math.max(.01,...days.map(d=>(d.chat||0)+(d.search||0)))
  return <article className="trend"><div className="row"><h2>近七天费用</h2><div className="key"><i/>对话<i/>搜索</div></div>
    <div className="plot">{days.map(d=>{
      const c=d.chat||0,s=d.search||0
      return <div className="bar" key={d.date} title={d.date+' · 对话 '+usd(c)+' · 搜索 '+usd(s)}>
        <b>{c+s?usd(c+s):'—'}</b>
        <svg width="100%" height="112" viewBox="0 0 50 112" preserveAspectRatio="none" aria-hidden="true">
          <rect fill="#b2cfa1" width="50" y={112*(1-(c+s)/peak)} height={112*s/peak}/>
          <rect fill="#23624f" width="50" y={112*(1-c/peak)} height={112*c/peak}/>
        </svg><span>{d.date.slice(5).replace('-','/')}</span>
      </div>
    })}</div>
  </article>
}

export function App() {
  const [data,setData]=useState<Snapshot>()
  const [ready,setReady]=useState(false)
  const [busy,setBusy]=useState(false)
  const [notice,setNotice]=useState('')
  const [draft,setDraft]=useState<Limits>()
  const generation=useRef(0)
  const dialog=useRef<HTMLDialogElement>(null)
  function failed(e:unknown,login=false) {
    const code=e instanceof Error?e.message:''
    if(code==='401'){setData(undefined);dialog.current?.close();setDraft(undefined)}
    setNotice(code==='401'?(login?'密码不正确，请重试。':''):code==='429'?'尝试次数过多，请稍后再试。':
      code==='409'?'限额已被更新，请关闭窗口并刷新后重试。':code==='422'?'请检查所有限额是否为有效正整数。':'暂时无法连接，请刷新重试。')
  }
  async function refresh(){
    const seq=++generation.current
    try {const value=await request<Snapshot>('usage'); if(seq===generation.current)setData(value)}
    catch(e){if(seq===generation.current)failed(e)}
    finally {setReady(true)}
  }
  useEffect(()=>{void refresh()},[])
  useEffect(()=>{
    if(!data)return
    const id=setInterval(()=>{if(!document.hidden && !dialog.current?.open && !busy)void refresh()},30000)
    return ()=>clearInterval(id)
  },[!!data,busy])
  async function action(fn:()=>Promise<void>,login=false){
    setBusy(true);setNotice('');generation.current++
    try{await fn()}catch(e){failed(e,login)}finally{setBusy(false)}
  }
  function signIn(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const input=e.currentTarget
    const password=new FormData(input).get('password')
    input.reset()
    void action(async()=>{await request('session','POST',{password});await refresh()},true)
  }
  function save(next:Limits){
    void action(async()=>{
      await request('limits','PUT',next)
      dialog.current?.close();setDraft(undefined)
      await refresh();setNotice('设置已保存。')
    })
  }
  const logo=<div className="brand-lockup"><img className="brand" alt="" src="/assets/design/dwellwise-logo.svg"/>Dwellwise</div>
  const status=notice && <p className="notice" role="status">{notice}</p>
  if(!ready)return <main className="login">正在读取用量…</main>
  if(!data)return <main className="login"><form onSubmit={signIn}>
    {logo}<p className="eyebrow">OPERATIONS</p><h1>用量管理</h1>
    <label>管理员密码<input name="password" type="password" autoComplete="current-password" required maxLength={128}/></label>
    <button disabled={busy}>登录管理后台</button>{status}
    <small>仅限管理员。找房用户请返回<a href="/">网站首页</a>。</small>
  </form></main>
  const l=data.limits
  return <><header><div className="wrap row">{logo}<div className="actions">
    <button className="plain" disabled={busy} onClick={()=>void action(refresh)}>刷新</button>
    <button className="plain" disabled={busy} onClick={()=>void action(async()=>{await request('session','DELETE');setData(undefined)})}>退出</button>
  </div></div></header>
  <main className="wrap"><section className="intro row"><div><p className="eyebrow">OPERATIONS / OPENAI</p>
    <h1>用量与预算</h1><span>{data.model} · {new Date(data.timestamp*1000).toLocaleTimeString('zh-CN')} 更新 · 每 30 秒刷新</span></div>
    <div className="actions">
      <button className="outline" disabled={busy} onClick={()=>{setDraft(l);setNotice('');dialog.current?.showModal()}}>调整限额</button>
      <button className={l.paused?'':'warning'} disabled={busy} onClick={()=>{
        if(confirm(l.paused?'恢复新的 AI、搜索、地点及通勤请求？':'暂停新的 AI、搜索、地点及通勤请求？已发出的请求仍可能计费。'))save({...l,paused:!l.paused})
      }}>{l.paused?'恢复付费功能':'暂停付费功能'}</button>
    </div></section>
    {l.paused && <p className="notice">付费功能已暂停。已发出的请求仍可能产生费用。</p>}
    {!draft && status}
    <section className="cards">{(['month','day','search'] as const).map(k=><Money key={k} name={labels[k]} cost={data[k]} limit={l[k]}/>)}</section>
    <p className="hint">按 UTC 自然月和滚动 24 小时统计。全站费用已包含搜索。预留包括进行中和用量未知的请求。仅统计启用后的线上估算，实际以供应商账单为准。</p>
    <section className="grid"><Trend days={data.daily}/><article><h2>过去 24 小时调用量</h2>
      {(Object.keys(provider) as (keyof typeof provider)[]).map(key=>{
        const u=data.usage[key]
        return <div className="meter" key={key}><div className="row"><b>{provider[key]}</b><span>{count(u.used)} / {count(u.limit)}</span></div>
          <progress aria-label={provider[key]} value={Math.min(u.limit,u.used)} max={u.limit}/></div>
      })}</article></section>
    <article className="accounts"><div className="row"><h2>本月用户用量</h2>
      <span>{count(data.totals.accounts)} 位用户 · {count(data.totals.calls)} 次请求 · {count(data.totals.tokens)} tokens</span></div>
      <div className="scroll"><table><thead><tr><th>匿名编号</th><th>对话轮数</th><th>API 请求</th><th>Tokens</th><th>估算费用</th></tr></thead>
      <tbody>{data.accounts.map(a=><tr key={a.account}><td>{a.account}</td><td>{a.turns}</td><td>{a.calls}</td><td>{count(a.tokens)}</td><td>{usd(a.spent)}</td></tr>)}</tbody></table></div>
      {!data.accounts.length&&<p className="hint">本月暂无已记录的调用。</p>}
      <small>按估算费用排序，最多显示 50 位。每位用户每分钟 {l.per_minute} 轮，24 小时内 {l.per_day} 轮。</small>
    </article>
  </main>
  <dialog ref={dialog} onClose={()=>setDraft(undefined)}>{draft&&<form onSubmit={e=>{e.preventDefault();save(draft)}}>
    <h2>调整限额</h2><p className="hint">保存后立即生效。已发出的请求不受影响。</p>
    {(Object.keys(labels) as (keyof typeof labels)[]).map(k=><label className="row" key={k}>
      {labels[k]}（{k.startsWith('per_')?'轮':'美元'}）
      <input type="number" step="1" min="1" required max={({day:1000,month:10000,search:1000,per_day:5000,per_minute:60})[k]}
        value={draft[k]||''} onChange={e=>setDraft({...draft,[k]:Number(e.target.value)})}/></label>)}
    {status}<div className="actions"><button type="button" className="plain" onClick={()=>dialog.current?.close()}>取消</button><button disabled={busy}>保存设置</button></div>
  </form>}</dialog></>
}
