import React, {useEffect, useRef, useState} from 'react'
import type {FormEvent, ReactNode} from 'react'
import {createRoot} from 'react-dom/client'
import {BrowserRouter, Link, NavLink, Route, Routes, useParams, useSearchParams} from 'react-router-dom'
import './styles.css'

type Row = Record<string, any>
type Page = {items: Row[], total: number, page: number, page_size: number}
type Option = [string | number, string]
const names: Record<string, string> = {
  todo:'待執行', in_progress:'進行中', review:'待驗收', done:'已完成', blocked:'BLOCKED', cancelled:'已取消',
  planning:'規劃中', active:'執行中', paused:'暫停', completed:'已完成', archived:'已封存',
  PASS_LIMITED:'限定 PASS', NOT_VERIFIED:'未驗證', blocker:'阻塞', risk:'風險', open:'未處理', mitigating:'處理中',
  resolved:'已解除', accepted:'已接受', low:'低', medium:'中', high:'高', critical:'重大',
  test_report:'測試報告', command_output:'指令輸出', log:'日誌', diff:'差異', screenshot_ref:'截圖參考',
  document_ref:'文件參考', review_note:'審查意見', other:'其他', created:'建立', updated:'更新',
  status_changed:'狀態變更', blocker_opened:'新增阻塞', blocker_closed:'解除阻塞', instruction_issued:'人工派工',
  evidence_added:'新增證據', evidence_voided:'作廢證據', approval_recorded:'記錄驗收', comment:'備註',
  local_executor:'本機執行者', chat_reviewer:'對話審查者', human:'人工',
}
const label = (value: string) => names[value] || value
const choices = (values: string[]): Option[] => values.map(x => [x,label(x)])
const statuses = ['todo','in_progress','review','blocked','done','cancelled']
const results = ['PASS','PASS_LIMITED','FAIL','ERROR','SKIP','BLOCKED','NOT_VERIFIED']
const priorities = ['P0','P1','P2','P3']
const severities = ['low','medium','high','critical']
const types = ['test_report','command_output','log','diff','screenshot_ref','document_ref','review_note','other']

class ApiError extends Error {
  constructor(message: string, readonly fields: Record<string,string> = {}) {super(message)}
}
async function api<T = Row>(path: string, method = 'GET', body?: Row): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api/v1' + path, {method, headers: {'X-Studio-Client':'web', 'Content-Type':'application/json'},
      body: method === 'GET' ? undefined : JSON.stringify(body || {})})
  } catch { throw new ApiError('無法連線到本機服務') }
  const data = await response.json()
  if (!response.ok) {
    const details = (data.error?.details || []) as {field:string,message:string}[]
    throw new ApiError(data.error?.message || '操作失敗', Object.fromEntries(details.map(d=>[d.field,d.message])))
  }
  return data as T
}
function useLoad<T = Row>(url: string, revision = 0) {
  const [data,setData] = useState<T>()
  const [error,setError] = useState('')
  useEffect(() => {
    let live = true
    setError('')
    setData(undefined)
    if (!url) return
    api<T>(url).then(value=>{if(live)setData(value)}).catch(e=>{if(live)setError(e.message)})
    return ()=>{live=false}
  },[url,revision])
  return {data,error}
}
const badge = (value:string) => <span className={'badge s-'+value}>{label(value)}</span>
function Heading({title, children}: {title:string,children?:ReactNode}) {
  return <header className="page-heading"><h1>{title}</h1>{children}</header>
}
function Notice({text, error=false}: {text:string,error?:boolean}) {
  return text ? <div role={error?'alert':'status'} className={error?'notice error':'notice'}>{text}</div> : null
}

type Field = {id:string, name:string, kind?:'long'|'date'|'number'|'check'|'select'|'multi', options?:Option[], required?:boolean, max?:number, pattern?:string, numeric?:boolean}
function Form({fields, initial={}, save, button='儲存'}:{fields:Field[],initial?:Row,save:(body:Row)=>Promise<void>,button?:string}) {
  const [error,setError] = useState('')
  const [issues,setIssues] = useState<Record<string,string>>({})
  const [busy,setBusy] = useState(false)
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const input = new FormData(event.currentTarget), body:Row = {}
    setError(''); setIssues({})
    for(const field of fields){
      const value = String(input.get(field.id) ?? '')
      if(field.required && !value.trim() && field.kind !== 'check') {
        setIssues({[field.id]:'請填寫此欄位'}); return
      }
      if(field.kind==='check')body[field.id] = field.numeric ? Number(input.has(field.id)) : input.has(field.id)
      else if(field.kind==='multi')body[field.id] = input.getAll(field.id).map(x=>field.numeric?Number(x):String(x))
      else if(field.kind==='number'||field.numeric) body[field.id]=value ? Number(value) : null
      else if(['task_code','due_date','sha256'].includes(field.id))body[field.id]=value || null
      else body[field.id]=value
    }
    setBusy(true)
    try { await save(body) }
    catch(e) {setError(e instanceof Error ? e.message : '操作失敗'); if(e instanceof ApiError)setIssues(e.fields)}
    finally {setBusy(false)}
  }
  return <form className="form" onSubmit={submit}>
    {fields.map(field=>{
      const {id,name,kind,required,max,options,pattern}=field
      const value = initial[id] ?? ''
      return <label key={id} className={kind==='check'?'check':'field'}>
        {kind==='check' ? <><input name={id} type="checkbox" defaultChecked={Boolean(value)}/>{name}</> : <>
          <span>{name}{required?' *':''}</span>
          {kind==='select'||kind==='multi' ? <select name={id} required={required} multiple={kind==='multi'} defaultValue={kind==='multi'?value||[]:value}>
            <option value="" disabled={required||kind==='multi'}>{required?'請選擇':'無'}</option>
            {options?.map(([code,text])=><option key={code} value={code}>{text}</option>)}
          </select> : kind==='long' ? <textarea name={id} defaultValue={value} required={required} maxLength={max} rows={3}/>
          : <input name={id} type={kind||'text'} defaultValue={value} required={required} maxLength={max} pattern={pattern}/>}
        </>}
        {issues[id]&&<small role="alert">{issues[id]}</small>}
      </label>
    })}
    <Notice text={error} error/>
    <button disabled={busy} type="submit">{busy?'處理中…':button}</button>
  </form>
}
const field=(id:string,name:string,required=false,max=200):Field=>({id,name,required,max})
const long=(id:string,name:string,max=20000,required=false):Field=>({id,name,max,required,kind:'long'})
const select=(id:string,name:string,options:Option[],required=false,numeric=false):Field=>({id,name,kind:'select',required,options,numeric})
const check=(id:string,name:string,numeric=false):Field=>({id,name,kind:'check',numeric})
const navigation:Option[]=[['/','儀表板'],['/projects','專案管理'],['/tasks','任務管理'],['/dispatch','AI 派工'],['/blockers','阻塞與風險'],['/evidence','證據與驗收']]

// Mount after module initialization.
const container = document.getElementById('root')
if (container) createRoot(container).render(<BrowserRouter><Shell/></BrowserRouter>)

function ApprovalForm({tasks,task,onSave}:{tasks:Option[],task?:number,onSave:()=>void}){
  const [selected,setSelected]=useState(task||0)
  const evidence=useLoad<Page>('/evidence?page_size=100&task_id='+selected)
  const fields:Field[]=[select('result','結果',choices(results.slice(0,-1)),true),field('reviewer','審查者',true,60),
    long('summary','摘要',20000,true),long('conditions','限定範圍／SKIP 不適用理由',9900),
    long('unverified_items','限定 PASS 未驗證事項',9900),
    {id:'evidence_ids',name:'引用同任務證據（可多選）',kind:'multi',numeric:true,
      options:evidence.data?.items.map(e=>[e.id,e.title])||[]},check('human_approved','我已人工核准此項 SKIP')]
  return <>{!task&&<label className="field">任務<select value={selected||''} onChange={e=>setSelected(Number(e.target.value))}>
    <option value="">請選擇任務</option>{tasks.map(([id,n])=><option value={id} key={id}>{n}</option>)}
  </select></label>}<Notice text={evidence.error} error/>
  {selected>0&&<Form key={selected} fields={fields} initial={{reviewer:'使用者'}} button="記錄驗收" save={async body=>{
    if(['FAIL','ERROR','BLOCKED'].includes(body.result)&&!window.confirm('確定記錄 '+body.result+'？'))return
    await api('/approvals','POST',{...body,task_id:selected});onSave()
  }}/>}</>
}
function Detail({resource}:{resource:'projects'|'tasks'}){
  const {id}=useParams()
  const [rev,bump]=useState(0),[note,setNote]=useState(''),[error,setError]=useState(''),[edit,setEdit]=useState(false),[state,setState]=useState('')
  const {data:row,error:loadError}=useLoad('/'+resource+'/'+id,rev)
  const {data:activity}=useLoad<Page>(resource==='tasks'?'/tasks/'+id+'/events':'/tasks?project_id='+id,rev)
  const related = resource==='tasks'?'task_id':'project_id'
  const {data:risks}=useLoad<Page>('/blockers?'+related+'='+id+'&status=open&status=mitigating',rev)
  const {data:proof}=useLoad<Page>('/evidence?'+related+'='+id+'&page_size=5',rev)
  const options=useOptions()
  const done=(message:string)=>{setNote(message);setError('');setEdit(false);setState('');bump(x=>x+1)}
  async function transition(target:string,fields:Row={}){
    if(!row)return
    if(['cancelled','done'].includes(target)||row.status==='done'){
      if(!window.confirm('確認將任務轉為「'+label(target)+'」？'))return
    }
    await api('/tasks/'+id+'/transition','POST',{to_status:target,expected_version:row.version,...fields})
    done('任務狀態已更新')
  }
  if(!row)return <><Heading title={captions[resource]}/><Notice text={loadError||'讀取中…'} error={Boolean(loadError)}/></>
  const archived=row.status==='archived'||row.project?.status==='archived'
  const withReason=(target:string)=>target==='cancelled'||['cancelled','done','review'].includes(row.status)&&target!=='done'
  return <><Link to={'/'+resource}>← 返回{captions[resource]}</Link><Heading title={row.name||row.title}>{badge(row.status)}</Heading>
    <Notice text={error} error/><Notice text={note}/>
    <section className="panel"><h2>基本資料</h2><p className="content">{row.description||'尚無說明。'}</p>
      <div className="actions">{row.priority&&badge(row.priority)}{row.verification_result&&badge(row.verification_result)}
        {row.due_date&&<span>截止日 {row.due_date}</span>}{row.assignee&&<span>代理 {row.assignee.display_name}</span>}</div>
      {row.workspace_path&&<p className="mono">{row.workspace_path}</p>}
      {row.project&&<p>專案　<Link to={'/projects/'+row.project.id}>{row.project.name}</Link></p>}
      {row.acceptance_criteria&&<><h3>驗收標準</h3><p className="content">{row.acceptance_criteria}</p></>}
      {!archived&&<button className="secondary" onClick={()=>setEdit(!edit)}>{edit?'取消編輯':'編輯'}</button>}
      {edit&&<Form key={row.version} initial={row} fields={resourceFields(resource,options.projects,options.tasks,options.agents,true)} save={async b=>{
        await api('/'+resource+'/'+id,'PATCH',{...b,expected_version:row.version});done('已更新資料')
      }}/>}
    </section>
    {resource==='projects'?<>
      <section className="panel"><h2>專案任務</h2><div className="actions"><Link to={'/tasks?project_id='+id}>查看專案任務清單</Link>
        {!archived&&<Link to={'/tasks/new?project_id='+id}>新增任務</Link>}</div>
        <Activity rows={activity?.items||[]} path="/tasks" empty="此專案目前沒有任務。"/></section>
      <section className="panel"><h2>阻塞與風險</h2><Link to={'/blockers?project_id='+id+(!archived?'&new=1':'')}>{archived?'查看紀錄':'新增阻塞／風險'}</Link>
        <ul>{risks?.items.map(r=><li key={r.id}>{r.title} {badge(r.severity)}</li>)}</ul></section>
      <section className="panel"><h2>近期證據</h2><Link to={'/evidence?project_id='+id}>查看專案證據</Link>
        <ul>{proof?.items.map(r=><li key={r.id}>{r.title} {badge(r.result)}</li>)}</ul></section>
      <section className="panel"><h2>{archived?'取消封存':'封存專案'}</h2>{archived?
        <button className="secondary" onClick={async()=>{try{await api('/projects/'+id+'/unarchive','POST',{expected_version:row.version});done('已取消封存')}catch(e){setError((e as Error).message)}}}>取消封存</button>:
        <Form fields={[field('confirm_code','確認專案代碼',true,40)]} button="封存專案" save={async b=>{
          if(!window.confirm('確定封存此專案？'))return
          await api('/projects/'+id+'/archive','POST',{...b,expected_version:row.version});done('專案已封存')
        }}/>}</section>
    </>:<>
      <section className="panel"><h2>任務狀態</h2><div className="actions">
        {row.allowed_transitions.map((target:string)=><button className="secondary" key={target} onClick={async()=>{
          if(target==='blocked'||withReason(target)){setState(target);return}
          try{await transition(target)}catch(e){setError((e as Error).message)}
        }}>轉為{label(target)}</button>)}
      </div>
      {row.status==='review'&&!row.allowed_transitions.includes('done')&&<p>完成任務前須有合格的驗收結果。</p>}
      {state&&<Form key={state} fields={state==='blocked'?[field('title','阻塞標題',true),select('severity','嚴重度',choices(severities),true),long('description','說明')]:[long('reason','轉換理由',2000,true)]}
        initial={{severity:'medium'}} button={'確認轉為'+label(state)} save={async b=>transition(state,state==='blocked'?{blocker:b}:b)}/>}
      <h3>未解除阻塞與風險</h3><ul>{risks?.items.map((b:Row)=><li key={b.id}>{b.title} {badge(b.severity)}</li>)}</ul>
      <Link to={'/blockers?task_id='+id+'&project_id='+row.project_id}>管理任務阻塞</Link>
      </section>
      <section className="panel"><h2>協作與驗收</h2>
        <div className="actions"><Link to={'/evidence?task_id='+id+'&project_id='+row.project_id}>查看證據</Link>
          {!archived&&<Link to={'/evidence?task_id='+id+'&project_id='+row.project_id+'&new=1'}>新增證據</Link>}</div>
        <ul>{proof?.items.map(r=><li key={r.id}>{r.title} {badge(r.result)}</li>)}</ul>
        {row.latest_approval&&<p>{badge(row.latest_approval.result)}　{row.latest_approval.summary}</p>}
        {!archived&&['in_progress','review','blocked'].includes(row.status)&&<details><summary>記錄驗收</summary><ApprovalForm task={Number(id)} tasks={options.tasks} onSave={()=>done('已記錄驗收')}/></details>}
        {!archived&&<details><summary>新增備註</summary><Form fields={[field('summary','摘要',true,2000),long('content','內容')]} save={async b=>{
          await api('/tasks/'+id+'/comments','POST',b);done('已新增備註')
        }}/></details>}
      </section>
      <section className="panel"><h2>時間軸</h2>{activity?.items.length?<ul className="activity">
        {activity.items.map(e=><li key={e.id}><span>{label(e.event_type)}　{e.summary}{e.to_status?' '+label(e.to_status):''}</span><time>{e.created_at}</time></li>)}
      </ul>:<p className="empty">尚無活動紀錄。</p>}</section>
      <details><summary>派工指令</summary><Dispatch fixedTask={Number(id)}/></details>
    </>}
  </>
}
function Dispatch({fixedTask}: {fixedTask?:number}){
  const [params]=useSearchParams()
  const [query,search]=useState(''),[task,setTask]=useState(fixedTask||Number(params.get('task_id')||0)),[agent,setAgent]=useState(0)
  const [text,setText]=useState(''),[warnings,setWarnings]=useState<string[]>([]),[feedback,setFeedback]=useState(''),[error,setError]=useState('')
  const [revision,bump]=useState(0),[busy,setBusy]=useState(false)
  const textarea=useRef<HTMLTextAreaElement>(null)
  const generation=useRef(0)
  const {data:tasks}=useLoad<Page>('/tasks?page_size=100&q='+encodeURIComponent(query))
  const {data:agents}=useLoad<Page>('/agents')
  const {data:defaults}=useLoad('/settings')
  const {data:history}=useLoad<Page>(task?'/tasks/'+task+'/events?event_type=instruction_issued':'/tasks?page_size=1',revision)
  const includeFields=[check('project_context','專案背景'),check('open_blockers','未解除阻塞'),check('evidence_summary','最近證據摘要'),check('latest_approval','最近驗收')]
  function reset(){generation.current++;setText('');setWarnings([]);setFeedback('');setError('')}
  async function copy(){
    if(!text.trim()||busy)return
    setBusy(true);setError('');setFeedback('')
    try {await navigator.clipboard.writeText(text)}
    catch {textarea.current?.focus();textarea.current?.select();setFeedback('無法使用剪貼簿，請按 Ctrl+C 手動複製。');setBusy(false);return}
    try {
      await api('/tasks/'+task+'/instructions/issue','POST',{agent_id:agent,text})
      setFeedback('已複製並記錄人工交接。');bump(x=>x+1)
      const record=await api('/tasks/'+task)
      if(record.status==='todo'&&window.confirm('是否將任務轉為進行中？')){
        await api('/tasks/'+task+'/transition','POST',{expected_version:record.version,to_status:'in_progress'})
        setFeedback('已記錄人工交接，任務已轉為進行中。')
      }
    } catch(e){setError('已複製。'+(e as Error).message)}
    finally {setBusy(false)}
  }
  return <><Heading title="AI 派工"/><Notice text="本功能產生可供人工交接的任務指令，不會直接連線或控制任何 AI。"/>
    <div className="columns"><section className="panel"><h2>產生指令</h2>
      {!fixedTask&&<label className="field">搜尋任務<input value={query} onChange={e=>search(e.target.value)}/></label>}
      <label className="field">任務<select disabled={busy||!!fixedTask} value={task||''} onChange={e=>{setTask(Number(e.target.value));reset()}}>
        <option value="">請選擇任務</option>{tasks?.items.map(t=><option value={t.id} key={t.id}>{t.task_code||'#'+t.id}　{t.title}</option>)}</select></label>
      <label className="field">代理<select disabled={busy} value={agent||''} onChange={e=>{setAgent(Number(e.target.value));reset()}}>
        <option value="">請選擇代理</option>{agents?.items.filter(a=>a.instruction_profile!=='human').map(a=><option value={a.id} key={a.id}>{a.display_name}</option>)}</select></label>
      {!!(task&&agent&&defaults)&&<Form key={task+':'+agent} fields={includeFields} initial={defaults} button="產生指令" save={async include=>{
        const run=++generation.current;setText('');setWarnings([])
        const preview=await api('/tasks/'+task+'/instructions/preview','POST',{agent_id:agent,include})
        if(run===generation.current){setText(preview.text);setWarnings(preview.warnings)}
      }}/>}
    </section><section className="panel"><h2>指令預覽</h2><Notice text={warnings.join('。')}/>
      <label className="field">可編輯指令<textarea className="mono" ref={textarea} rows={16} value={text} disabled={!text&&!task||busy} onChange={e=>setText(e.target.value)} placeholder="選擇任務與代理後產生指令"/></label>
      <button disabled={!text.trim()||!task||!agent||busy} onClick={()=>void copy()}>複製並記錄派工</button>
      <Notice text={feedback}/><Notice text={error} error/>
    </section></div>
    <section className="panel"><h2>派工紀錄</h2>{!!task&&history?.items.length?history.items.map(e=>{
      const p=JSON.parse(e.payload_json);return <details key={e.id}><summary>{p.agent_code}　{e.created_at}</summary><pre>{p.text}</pre><p className="mono">{p.text_sha256}</p></details>
    }):<p className="empty">所選任務尚無人工派工紀錄。</p>}</section>
  </>
}
function Settings(){
  const [revision,bump]=useState(0),[selected,setSelected]=useState<Row>(),[newAgent,setNew]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState('')
  const {data:info,error:loadError}=useLoad('/system/info',revision)
  const {data:defaults}=useLoad('/settings',revision)
  const {data:agents}=useLoad<Page>('/agents?include_inactive=true&page_size=100',revision)
  const {data:backups}=useLoad('/system/backups',revision)
  const changed=(text:string)=>{setMessage(text);setError('');bump(x=>x+1)}
  async function action(path:string,body:Row,success:string){try{
    const result=await api(path,'POST',body);changed(result.sha256?success+'，SHA-256 '+result.sha256:success)
  }catch(e){setError((e as Error).message)}}
  const agentFields:Field[]=[field('display_name','顯示名稱',true,60),select('instruction_profile','指令類型',choices(['local_executor','chat_reviewer','human']),true),
    long('role_description','角色說明',2000),{id:'sort_order',name:'排序',kind:'number',required:true},check('is_active','啟用代理',true)]
  return <><Heading title="系統設定"/><Notice text={error||loadError} error/><Notice text={message}/>
    <section className="panel"><h2>AI 代理</h2><p>本系統不保存 AI 帳號憑證。</p>
      <button className="secondary" onClick={()=>{setSelected(undefined);setNew(!newAgent)}}>{newAgent?'關閉表單':'新增代理'}</button>
      <ul className="activity">{agents?.items.map(a=><li key={a.id}><span>{a.display_name} · {label(a.instruction_profile)} · {a.is_active?'啟用':'停用'}</span>
        <button className="secondary" onClick={()=>{setSelected(a);setNew(false)}}>編輯</button></li>)}</ul>
      {(newAgent||selected)&&<Form key={selected?.id||'new'} fields={newAgent?[{...field('code','代碼',true,40),pattern:'[a-z0-9_]{2,40}'},...agentFields]:agentFields}
        initial={selected||{is_active:1,sort_order:100}} save={async b=>{
          if(selected?.is_active&&!b.is_active&&!window.confirm('確定停用此代理？'))return
          await api(selected?'/agents/'+selected.id:'/agents',selected?'PATCH':'POST',selected?{...b,expected_version:selected.version}:b)
          setSelected(undefined);setNew(false);changed('已儲存代理')
        }}/>}
    </section>
    <section className="panel"><h2>派工預設</h2>{defaults&&<Form fields={[check('project_context','專案背景'),check('open_blockers','未解除阻塞'),check('evidence_summary','證據摘要'),
      check('latest_approval','最近驗收'),{id:'evidence_limit',name:'摘要筆數（1–10）',kind:'number',required:true}]} initial={defaults}
      save={async b=>{await api('/settings','PATCH',b);changed('設定已儲存')}}/>}</section>
    <section className="panel"><h2>資料庫與備份</h2>{info&&<><p className="mono">{info.db_path}</p><p>Schema {info.schema_version} · {info.db_size} bytes · 完整性 {info.integrity}</p></>}
      <button onClick={()=>void action('/system/backups',{},'備份完成')}>立即備份</button>
      <p>備份還原介面尚未開發。</p>{backups?.items.length?<ul className="activity">{backups.items.map((b:Row)=><li key={b.file_name}>
        <div>{b.file_name} · {b.size} bytes · <time>{b.created_at}</time><small className="mono">{b.sha256}</small></div>
        <button className="secondary" onClick={()=>void action('/system/backups/'+b.file_name+'/verify',{},'備份驗證通過')}>驗證備份</button>
      </li>)}</ul>:<p className="empty">尚無備份。</p>}
    </section>
    <section className="panel"><h2>系統資訊</h2>{info&&<p>版本 {info.app_version} · Python {info.python_version} · SQLite {info.sqlite_version} · {info.address}</p>}
      <button className="danger" onClick={()=>{if(window.confirm('停止後本頁將無法操作，需再次雙擊 START_STUDIO.cmd 啟動。'))void action('/system/shutdown',{confirmed:true},'服務正在停止')}}>停止服務</button></section>
  </>
}
function Shell(){
  const {data:modules,error}=useLoad<Row[]>('/modules')
  return <div className="shell">
    <aside><Link className="brand" to="/"><strong>Personal AI Studio</strong><span>Mission Control</span></Link>
      <nav aria-label="主要導覽">{navigation.map(([url,name])=><NavLink end={url==='/'} key={url} to={String(url)}>{name}</NavLink>)}</nav>
      <div className="nav-label">工具模組</div>
      <nav aria-label="工具模組">{modules?.map(m=><NavLink key={m.id} to={'/modules/'+m.id}>{m.name}{m.status==='blocked'&&<span className="dot" aria-label="BLOCKED"/>}</NavLink>)}</nav>
      <Notice text={error} error/>
      <nav className="settings-link"><NavLink to="/settings">系統設定</NavLink></nav>
    </aside>
    <main><Routes>
      <Route path="/" element={<Dashboard/>}/>
      <Route path="/projects" element={<Records resource="projects"/>}/><Route path="/projects/:id" element={<Detail resource="projects"/>}/>
      <Route path="/tasks" element={<Records resource="tasks"/>}/><Route path="/tasks/:id" element={<Detail resource="tasks"/>}/>
      <Route path="/tasks/new" element={<Records resource="tasks" startCreate/>}/>
      <Route path="/blockers" element={<Records resource="blockers"/>}/>
      <Route path="/evidence" element={<Records resource="evidence"/>}/>
      <Route path="/dispatch" element={<Dispatch/>}/>
      <Route path="/settings" element={<Settings/>}/>
      <Route path="/modules/:id" element={<Module modules={modules}/>}/>
      <Route path="*" element={<Heading title="找不到頁面"><Link to="/">返回首頁</Link></Heading>}/>
    </Routes></main>
  </div>
}
function Dashboard(){
  const {data,error}=useLoad('/dashboard')
  const cards: [string,string,string][]=[['in_progress','進行中任務','/tasks?status=in_progress'],['review','待驗收','/tasks?status=review'],
    ['blocked','BLOCKED','/tasks?status=blocked'],['high_risks','未解決高風險','/blockers?kind=risk&severity=high&severity=critical&status=open&status=mitigating']]
  return <><Heading title="儀表板"/><Notice text={error} error/>
    {data ? <><div className="metrics">{cards.map(([key,name,url])=><Link key={key} to={url} className="metric"><span>{name}</span><strong>{data.counts[key]}</strong></Link>)}</div>
      <div className="columns"><section className="panel"><h2>需要我處理</h2>
        <Activity rows={data.needs_attention} path="/tasks" empty="目前沒有需要處理的任務或阻塞。"/>
      </section><section className="panel"><h2>執行中專案</h2><Activity rows={data.active_projects} path="/projects" empty="目前沒有執行中的專案。"/></section></div>
      <section className="panel"><h2>最近活動</h2>{data.recent_activity.length?<ul className="activity">{data.recent_activity.map((e:Row)=><li key={e.id}><Link to={'/tasks/'+e.task_id}>{label(e.event_type)}　{e.summary}</Link><time>{e.created_at}</time></li>)}</ul>:<p className="empty">尚無活動紀錄。</p>}</section></>:!error&&<p>讀取中…</p>}
  </>
}
function Activity({rows,path,empty}:{rows:Row[],path:string,empty:string}){
  return rows.length?<ul className="activity">{rows.map(r=><li key={(r.record_type||'')+r.id}><div>
    <Link to={r.record_type==='blocker'?'/blockers?record='+r.id:path+'/'+r.id}>{r.code} {r.title||r.name}</Link>
    {r.task_stats&&<small>{statuses.filter(s=>r.task_stats[s]).map(s=>label(s)+' '+r.task_stats[s]).join(' · ')}　未解除阻塞／風險 {r.unresolved_blockers}</small>}
  </div>{badge(r.status)}</li>)}</ul>:<p className="empty">{empty}</p>
}
function Module({modules}:{modules?:Row[]}){
  const {id}=useParams()
  const m=modules?.find(x=>x.id===id)
  if(!m)return <Heading title={modules?'找不到模組':'讀取中…'}/>
  return <><Heading title={m.name}/><section className="panel"><p>{m.description}</p>{m.status==='blocked'?badge('blocked'):<span className="badge">尚未開發</span>}
    {m.blocked_reason&&<p>{m.blocked_reason}</p>}<h2>預計接入的共用能力</h2><ul>{m.capabilities.map((x:string)=><li key={x}>{x}</li>)}</ul></section></>
}
const captions:Record<string,string>={projects:'專案管理',tasks:'任務管理',blockers:'阻塞與風險',evidence:'證據與驗收',approvals:'驗收紀錄'}
const projectStatuses=choices(['planning','active','paused','completed'])
function resourceFields(resource:string, projects:Option[],tasks:Option[],agents:Option[],editing=false):Field[]{
  const project=select('project_id','專案',projects,true,true), task=select('task_id','任務',tasks,false,true)
  const priority=select('priority','優先度',choices(priorities),true)
  if(resource==='projects')return [...editing?[]:[{...field('code','專案代碼',true,40),pattern:'[A-Za-z0-9_\\-]{2,40}'}],field('name','名稱',true,120),
    long('description','背景'),select('status','狀態',projectStatuses,true),priority,field('workspace_path','工作區路徑',false,260)]
  if(resource==='tasks')return [...editing?[]:[project],{...field('task_code','任務代碼',false,60),pattern:'[A-Za-z0-9_\\-]{1,60}'},field('title','標題',true),
    long('description','任務說明'),long('acceptance_criteria','驗收標準'),long('scope_allowed','授權範圍',10000),long('scope_forbidden','禁止事項',10000),
    long('deliverables','交付物',10000),long('stop_conditions','安全停止條件',10000),select('assignee_agent_id','負責代理',agents,false,true),priority,{id:'due_date',name:'截止日',kind:'date'}]
  if(resource==='blockers')return [...editing?[]:[project,task,select('kind','類型',choices(['blocker','risk']),true),check('blocks_task','阻塞任務',true)],
    field('title','標題',true),long('description','說明'),select('severity','嚴重度',choices(severities),true),field('owner','負責人',false,60),long('mitigation','處理方式',10000)]
  return [project,task,select('evidence_type','證據類型',choices(types),true),field('title','標題',true),long('content','內容',200000),
    field('reference','參考位置',false,500),{...field('sha256','SHA-256',false,64),pattern:'[0-9a-f]{64}'},
    select('result','結果',choices(results),true),select('source_agent_id','來源代理',agents,false,true)]
}
function useOptions(){
  const {data:p}=useLoad<Page>('/projects?page_size=100')
  const {data:t}=useLoad<Page>('/tasks?page_size=100')
  const {data:a}=useLoad<Page>('/agents?page_size=100')
  return {
    ready:Boolean(p&&t&&a),
    projects:p?.items.map(x=>[x.id,x.code+' · '+x.name] as Option)||[],
    tasks:t?.items.map(x=>[x.id,(x.task_code||'#'+x.id)+' · '+x.title] as Option)||[],
    agents:a?.items.map(x=>[x.id,x.display_name] as Option)||[],
  }
}
function Records({resource,startCreate=false}:{resource:string,startCreate?:boolean}){
  const [view,setView]=useState(resource)
  useEffect(()=>setView(resource),[resource])
  return <RecordView key={resource+view+startCreate} resource={view} evidenceTab={resource==='evidence'} onTab={setView} startCreate={startCreate}/>
}
function RecordView({resource,evidenceTab,onTab,startCreate}:{resource:string,evidenceTab:boolean,onTab:(value:string)=>void,startCreate:boolean}){
  const [params,setParams]=useSearchParams()
  const [rev,refresh]=useState(0),[creating,setCreating]=useState(startCreate||params.has('new')),[selected,setSelected]=useState<Row>(),[note,setNote]=useState(''),[err,setErr]=useState('')
  const options=useOptions()
  const query=new URLSearchParams(params)
  if(resource==='blockers'&&!query.has('status')&&!query.has('all_status')){query.append('status','open');query.append('status','mitigating')}
  const {data,error}=useLoad<Page>('/'+resource+'?'+query,rev)
  const {data:linkedRecord,error:recordError}=useLoad(params.has('record')?'/'+resource+'/'+params.get('record'):'')
  useEffect(()=>{if(params.has('record')&&linkedRecord?.id)setSelected(linkedRecord)},[linkedRecord,params])
  const filter=(k:string,values:string[])=>{
    const next=new URLSearchParams(params)
    next.delete(k);next.delete('page')
    if(k==='status'&&resource==='blockers')next.set('all_status','1')
    values.filter(Boolean).forEach(v=>next.append(k,v));setParams(next,{replace:true})
  }
  const filters:Field[] = resource==='projects'?[select('status','狀態',[...projectStatuses,['archived','已封存']]),select('priority','優先度',choices(priorities))]
    :resource==='tasks'?[select('status','狀態',choices(statuses)),select('priority','優先度',choices(priorities)),select('project_id','專案',options.projects),select('assignee_agent_id','代理',options.agents),select('verification_result','驗收',choices(results))]
    :resource==='blockers'?[select('kind','類型',choices(['blocker','risk'])),select('severity','嚴重度',choices(severities)),select('status','狀態',choices(['open','mitigating','resolved','accepted'])),select('project_id','專案',options.projects)]
    :[select('project_id','專案',options.projects),select('task_id','任務',options.tasks),select('result','結果',choices(results)),...resource==='evidence'?[select('evidence_type','證據類型',choices(types))]:[]]
  const changed=(message:string)=>{refresh(x=>x+1);setNote(message);setCreating(false);setSelected(undefined)}
  async function action(path:string,method:string,body:Row,message:string){setErr('');try{const row=await api(path,method,body);changed(row.restored_status?'任務已自動恢復為'+label(row.restored_status):message)}catch(e){setErr((e as Error).message)}}
  const showDetail=resource==='projects'||resource==='tasks'
  return <><Heading title={captions[resource]}><button onClick={()=>{setCreating(!creating);setSelected(undefined)}}>{creating?'關閉表單':'新增'+({projects:'專案',tasks:'任務',blockers:'阻塞／風險',evidence:'證據',approvals:'驗收'}[resource])}</button></Heading>
    {evidenceTab&&<div className="tabs"><button className={resource==='evidence'?'selected':''} onClick={()=>{setParams({});onTab('evidence')}}>證據</button><button className={resource==='approvals'?'selected':''} onClick={()=>{setParams({});onTab('approvals')}}>驗收紀錄</button></div>}
    <Notice text={error||err||(params.has('record')?recordError:'')} error/><Notice text={note}/>
    {creating&&<section className="panel">{!options.ready?<p>讀取選項中…</p>:resource==='approvals'?<ApprovalForm tasks={options.tasks} onSave={()=>changed('已記錄驗收')}/>
      :<Form fields={resourceFields(resource,options.projects,options.tasks,options.agents)}
      initial={{status:'active',priority:'P2',kind:'blocker',severity:'medium',result:'NOT_VERIFIED',project_id:params.get('project_id')||'',task_id:params.get('task_id')||''}}
      save={async body=>{await api('/'+resource,'POST',body);changed('已新增紀錄')}}/>}</section>}
    <section className="panel">
      {resource==='tasks'&&<div className="tabs">{['',...statuses].map(s=><button key={s} className={(params.get('status')||'')===s?'selected':''} onClick={()=>filter('status',[s])}>{s?label(s):'全部'}</button>)}</div>}
      <div className="filters">{resource!=='approvals'&&<label>搜尋<input placeholder="輸入關鍵字" value={params.get('q')||''} onChange={e=>filter('q',[e.target.value])}/></label>}
      {filters.map(f=>resource==='tasks'&&f.id==='status'?
        <label key={f.id}>狀態（可多選）<select size={3} multiple value={params.getAll(f.id)} onChange={e=>filter(f.id,Array.from(e.target.selectedOptions,o=>o.value))}>
          {f.options?.map(([id,n])=><option key={id} value={id}>{n}</option>)}</select></label>:
        <label key={f.id}>{f.name}<select value={params.get(f.id)||''} onChange={e=>filter(f.id,[e.target.value])}>
          <option value="">{resource==='blockers'&&f.id==='status'&&!params.has('all_status')?'未解決':'全部'}</option>{f.options?.map(([id,n])=><option key={id} value={id}>{n}</option>)}
        </select></label>)}
      {['projects','evidence'].includes(resource)&&<label className="check"><input type="checkbox" checked={params.get(resource==='projects'?'include_archived':'include_voided')==='true'} onChange={e=>filter(resource==='projects'?'include_archived':'include_voided',[e.target.checked?'true':''])}/>{resource==='projects'?'顯示已封存':'顯示已作廢'}</label>}
      <button className="secondary" onClick={()=>setParams({})}>清除篩選</button></div>
      {data?.items.length ? <div className="table-wrap"><table><thead><tr><th>名稱</th><th>狀態／結果</th><th>更新時間</th><th>操作</th></tr></thead>
      <tbody>{data.items.map(r=><tr key={r.id} className={r.voided_at?'voided':''}><td>{showDetail?<Link to={'/'+resource+'/'+r.id}>{r.code||r.task_code} {r.name||r.title}</Link>:r.title||r.summary}
        <small>{r.kind&&label(r.kind)} {r.severity&&label(r.severity)} {r.evidence_type&&label(r.evidence_type)} {r.priority} {r.due_date} {r.voided_at&&'已作廢'}</small>
        <small>{r.project_name} {r.task_title} {r.agent_name} {r.owner} {r.blocks_task===1&&'阻塞任務'}
          {r.task_stats&&'進行中 '+(r.task_stats.in_progress||0)+'／'+r.task_total+' · 未解除 '+r.unresolved_blockers}</small></td>
        <td>{badge(r.status||r.result)} {r.verification_result&&badge(r.verification_result)}</td><td><time>{r.updated_at||r.created_at}</time></td>
        <td>{showDetail?<Link to={'/'+resource+'/'+r.id}>開啟</Link>:<button className="secondary" onClick={()=>{setSelected(r);setCreating(false)}}>檢視</button>}</td></tr>)}</tbody></table></div>
      :<p className="empty">{data?(params.size?'沒有符合篩選條件的資料。':'目前沒有紀錄。'):'讀取中…'}</p>}
      {data&&data.total>data.page_size&&<div className="actions">{[-1,1].map(step=><button key={step} disabled={step<0?data.page===1:data.page*data.page_size>=data.total} className="secondary" onClick={()=>{const next=new URLSearchParams(params);next.set('page',String(data.page+step));setParams(next)}}>{step<0?'上一頁':'下一頁'}</button>)}<span>第 {data.page} 頁，共 {data.total} 筆</span></div>}
    </section>
    {selected&&<section className="panel"><header className="page-heading"><h2>{selected.title||'驗收詳情'}</h2><button className="secondary" onClick={()=>setSelected(undefined)}>關閉</button></header>
      <p className="content">{selected.content||selected.description||selected.summary}</p>
      {selected.reference&&<p>參考位置　{selected.reference}</p>}{selected.sha256&&<p className="mono">{selected.sha256}</p>}
      {selected.conditions&&<p className="content">{selected.conditions}</p>}{selected.void_reason&&<p>作廢理由　{selected.void_reason}</p>}
      {resource==='evidence'&&!selected.voided_at&&<Form fields={[long('reason','作廢理由',2000,true)]} button="作廢證據" save={async b=>{if(window.confirm('確定作廢這份證據？'))await action('/evidence/'+selected.id+'/void','POST',b,'證據已作廢')}}/>}
      {resource==='blockers'&&['open','mitigating'].includes(selected.status)&&<>
        <Form key={'edit'+selected.id} fields={resourceFields(resource,[],[],[],true)} initial={selected} save={async b=>{await api('/blockers/'+selected.id,'PATCH',{...b,expected_version:selected.version});changed('阻塞已更新')}}/>
        {selected.status==='open'&&<button className="secondary" onClick={()=>void action('/blockers/'+selected.id,'PATCH',{status:'mitigating',expected_version:selected.version},'已標為處理中')}>標為處理中</button>}
        <Form key={'close'+selected.id} fields={[select('status','結案結果',choices(selected.kind==='risk'?['resolved','accepted']:['resolved']),true),long('resolution','處理結果',10000,true)]}
          initial={{status:'resolved'}} button="結案" save={async b=>{if(b.status==='accepted'&&!window.confirm('確定接受此風險？'))return;await action('/blockers/'+selected.id+'/close','POST',{...b,expected_version:selected.version},'紀錄已結案')}}/>
      </>}
    </section>}
  </>
}
