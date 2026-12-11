import {afterEach,expect,it,vi} from 'vitest'
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react'
import {App} from './main'

afterEach(()=>{cleanup();vi.restoreAllMocks();vi.unstubAllGlobals()})
it('requires a separate login, uses the current revision, pauses and signs out',async()=>{
  let logged=false
  let limits={day:20,month:80,search:20,per_day:50,per_minute:5,revision:0,paused:false}
  const cost={spent:1.5,held:.5},counter={used:3,limit:50}
  vi.stubGlobal('fetch',vi.fn(async(path:string,init:RequestInit)=>{
    const body=init.body?JSON.parse(String(init.body)):{}
    if(path.endsWith('/session'))logged=init.method==='POST'&&body.password==='test-only'
    if(path.endsWith('/limits')){
      expect(logged).toBe(true)
      expect(body.revision).toBe(limits.revision)
      limits={...body,revision:limits.revision+1}
    }
    return new Response(JSON.stringify({limits,day:cost,month:cost,search:cost,daily:[],accounts:[],timestamp:1,
      usage:{search:counter,travel:counter,places:counter},totals:{tokens:0,accounts:0,calls:0}}),
      {status:!logged&&path.endsWith('/usage')?401:200})
  }))
  vi.spyOn(window,'confirm').mockReturnValue(true)
  render(<App/>)
  const dialog=document.querySelector('dialog')
  expect(dialog).toBeNull()
  fireEvent.change(await screen.findByLabelText('管理员密码'),{target:{value:'test-only'}})
  fireEvent.click(screen.getByText('登录管理后台'))
  expect(await screen.findByText('剩余 $78.00')).toBeVisible()
  const d=document.querySelector('dialog')!
  d.showModal=()=>d.setAttribute('open','')
  d.close=()=>d.removeAttribute('open')
  fireEvent.click(screen.getByText('调整限额'))
  fireEvent.change(screen.getByRole('spinbutton',{name:/全站 · 每月/}),{target:{value:'70'}})
  fireEvent.click(screen.getByText('保存设置'))
  expect(await screen.findByText('剩余 $68.00')).toBeVisible()
  fireEvent.click(screen.getByText('暂停付费功能'))
  await waitFor(()=>expect(screen.getByText('恢复付费功能')).toBeEnabled())
  expect(limits.paused).toBe(true)
  fireEvent.click(screen.getByText('退出'))
  expect(await screen.findByLabelText('管理员密码')).toBeVisible()
  expect(screen.queryByText('本月用户用量')).toBeNull()
})
