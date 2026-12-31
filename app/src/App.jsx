import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import {
  Activity, Box, Boxes, Brush, Check, ChevronLeft, ChevronRight, CircleAlert,
  Clipboard, Database, ExternalLink, FileBox, FolderOpen, Image as Picture,
  Layers3, LoaderCircle, Pause, Play, RefreshCw, Search, Settings2, Sticker, X
} from "lucide-react";
import mark from "../mark.svg";

const names = { concrete_block_01: "Бетонный блок", concrete_block_fab: "Блок с мхом",
  metal_container_01: "Контейнер", tire_01: "Покрышка", old_sofa_01: "Диван", trash_bag_01: "Мусорный пакет" };
const views = { ue_eye: "Общий вид", ue_close: "Детали", ue_scale: "Масштаб", ue_collision: "Коллизия" };
const kinds = [
  ["material", "Материалы", Layers3, "painted metal"], ["mesh", "Меши", Box, "rubble"],
  ["decal", "Декали", Sticker, "rust leak"], ["brush", "Кисти", Brush, "crack"],
];
const stages = {
  export: "Экспорт FBX и текстур", all: "Сборка и импорт в UE5", mesh: "Только геометрия",
  check: "Проверка рецепта", maps: "Карты вариантов", variants: "Варианты в UE5",
  doctor: "Диагностика окружения", validate: "Проверка готового ассета", reference: "Референс SDXL"
};
const number = n => n == null ? "—" : n.toLocaleString("ru-RU");
const time = t => new Date(t * 1000).toLocaleTimeString("ru-RU", {hour:"2-digit", minute:"2-digit"});
const label = item => names[item.id] || item.id;
const databaseKind = kind => kind === "mesh" ? "3d-model" : kind;
const spinner = <LoaderCircle className="spin" />;

function Index({status:s, control, busy}) {
  const running = s?.running || s?.started;
  const title = !s ? "Читаю каталог" : s.paused ? "На паузе" : s.retryAt ? "Повтор в " + time(s.retryAt)
    : running ? "Сверка с Fab" : s.error ? "Сбой обновления" : s.complete ? "Каталог собран" : "Неполный каталог";
  const confirm = useRef(null);
  return <section className="index" aria-label="Индекс Megascans">
    <h3><Database /> Megascans</h3>
    <div className="figures">{number(s?.scanned)} <small>из {number(s?.expected)}</small></div>
    <progress aria-label="Проверено названий" value={s?.scanned || 0} max={s?.expected || 1}/>
    <div className="line"><span>{title}</span>{s?.missing > 0 && <small>Ещё {number(s.missing)}</small>}</div>
    {s?.error && <p className="warn">{s.error}</p>}
    <div className="actions">
      <button disabled={busy} onClick={() => control(running && !s.paused ? "pause" : "check")}>
        {busy ? spinner : running && !s.paused ? <Pause/> : <RefreshCw/>}
        {running && !s.paused ? "Пауза" : s?.paused ? "Продолжить" : "Обновить"}
      </button>
      <button className="quiet" disabled={!s || busy || running} onClick={()=>confirm.current.showModal()}>Полный обход</button>
      <dialog ref={confirm} aria-labelledby="refresh-title">
        <h2 id="refresh-title">Заново проверить все названия?</h2>
        <p>Полный обход занимает несколько часов. Старые названия останутся доступны для поиска.</p>
        <form method="dialog" className="actions">
          <button autoFocus>Отмена</button>
          <button className="primary" onClick={()=>control("refresh")}>Начать обход</button>
        </form>
      </dialog>
    </div>
  </section>;
}

function Bounds({size}) {
  if (!Array.isArray(size) || size.length !== 3 || !size.every(n=>n>0)) return <p>Нет локального кадра</p>;
  const [x,y,z] = size;
  const scale = Math.min(312/(x+y),175/((x+y)*0.4+z));
  const a = x*scale, b = y*scale, c = z*scale;
  const point = (i,j,k) => [220-(a-b)/2+a*i-b*j, 120+((a+b)*.4+c)/2-(a*i+b*j)*.4-c*k];
  const face = (...p) => p.map(v=>point(...v).join(",")).join(" ");
  return <svg className="bounds" viewBox="0 0 440 252" role="img" aria-label={"Габариты " + size.join(" на ") + " см"}>
    <g stroke="currentColor" strokeLinejoin="round" fill="currentColor">
      <polygon fillOpacity=".08" points={face([0,0,0],[1,0,0],[1,0,1],[0,0,1])}/>
      <polygon fillOpacity=".16" points={face([0,0,0],[0,1,0],[0,1,1],[0,0,1])}/>
      <polygon fillOpacity=".28" points={face([0,0,1],[1,0,1],[1,1,1],[0,1,1])}/>
      <polyline fill="none" strokeDasharray="4 4" points={face([1,0,0],[1,1,0],[0,1,0])}/>
    </g>
    <text x="220" y="238" textAnchor="middle" fill="currentColor">{size.join(" × ")} см</text>
  </svg>;
}

function Asset({item, recipes, run, working, fail}) {
  const [stage,setStage]=useState("export");
  const [extras,setExtras]=useState(false);
  const [resume,setResume]=useState(true);
  const [recipe,setRecipe]=useState(item.profile || '');
  const [count,setCount]=useState(3);
  const [seed,setSeed]=useState(42891);
  const [view,setView]=useState(item.views?.[0]);
  const [picture,setPicture]=useState(null);
  const current=view || item.views?.[0];
  const building = ["mesh","export","all"].includes(stage);
  const custom = ["variants","maps","check"].includes(stage);
  const available=recipes.filter(r=>r.profile===item.profile);
  useEffect(()=>{
    let live=true;
    setPicture(null);
    if(current) invoke("local_view",{asset:item.id,view:current}).then(src=>{
      if(live) setPicture(src);
    }).catch(e=>{if(live) {setPicture(false); fail(String(e));}});
    return ()=>{live=false;};
  },[item.id,current,item]);
  function submit(e){
    e.preventDefault();
    run({asset:item.id,stage,recipe:recipe || "",count:Number(count),seed:Number(seed),resume,
      variants:extras && !item.customBase && ["export","all"].includes(stage)});
  }
  if(item.invalid) return <p role="alert">Проверьте manifest.json в папке {item.id}</p>;
  return <div className="asset">
    <section className="viewer">
      <div className="line">
        <h1>{label(item)}</h1>
        <button className="quiet" onClick={()=>invoke("reveal",{asset:item.id}).catch(e=>fail(String(e)))}><FolderOpen/> Папка</button>
      </div>
      <p className="description">{item.description}</p>
      <div className="frame">
        {current && picture !== false ? picture ? <img src={picture} alt={label(item)+" · "+views[current]}/> : spinner : <Bounds size={item.dimensions}/>}
      </div>
      <div className="angles">{current && picture !== false ? item.views.map(v=>
        <button key={v} aria-pressed={current===v} onClick={()=>setView(v)}>{views[v]}</button>) :
        <p>Габариты из манифеста. Кадр появится после сборки в UE5.</p>}</div>
    </section>
    <form className="options" onSubmit={submit}>
      <h2>Параметры модели</h2>
      <dl>
        <dt>Габариты, см</dt><dd>{item.dimensions?.join(" × ")}</dd>
        <dt>Материал</dt><dd>{item.material}</dd>
        <dt>Текстуры</dt><dd>{number(item.resolution)} px</dd>
        <dt>Геометрия</dt><dd>{item.mode==="procedural"?"Процедурная":"Из изображения"}</dd>
        <dt>Файл FBX</dt><dd>{item.exported ? "В папке export" : "Нет файла"}</dd>
      </dl>
      <h2>Сборка</h2>
      <label>Операция<select value={stage} onChange={e=>setStage(e.target.value)}>
        {Object.entries(stages).map(([v,name])=>(v!=="reference" || item.reference) && <option key={v} value={v}>{name}</option>)}
      </select></label>
      {building && <>
        {stage!=="mesh" && !item.customBase && <label className="tick"><input type="checkbox" checked={extras} onChange={e=>setExtras(e.target.checked)}/>Варианты по умолчанию</label>}
        <label className="tick"><input type="checkbox" checked={resume} onChange={e=>setResume(e.target.checked)}/>Использовать проверенный кеш</label>
      </>}
      {custom && <>
        <label>Рецепт<select required value={recipe} onChange={e=>setRecipe(e.target.value)}>
          {available.map(({name})=><option key={name}>{name}</option>)}
        </select></label>
        <div className="pair">
          <label>Копий<input required type="number" min="1" max="50" value={count} onChange={e=>setCount(e.target.value)}/></label>
          <label>Seed<input required type="number" min="0" max="4294967295" value={seed} onChange={e=>setSeed(e.target.value)}/></label>
        </div>
        {item.customBase && <p>Для Fab-блока нужен рецепт с чистыми картами BC, N и ORM.</p>}
      </>}
      <button className="primary" disabled={!!working}>{working ? spinner : <Play/>}{working ? "Задача выполняется" : stage==="check" ? "Проверить рецепт" : "Запустить"}</button>
      <p>{({all:"Импорт в проект UE5 обновит ассет.",variants:"UE5 откроет отдельную тестовую сцену.",maps:"Сначала выполните экспорт FBX.",export:"Модель и карты сохранятся в export без запуска UE5.",reference:"Использует локальный ComfyUI и SDXL.",check:"Без запуска Blender и Unreal Engine."})[stage]}</p>
    </form>
  </div>;
}

function Candidate({item,save,fail}) {
  const [src,setSrc]=useState("");
  const [loading,setLoading]=useState(false);
  const [copied,setCopied]=useState(false);
  async function action(action) {
    setLoading(true);
    try {
      const data=await invoke("fab_item",{uid:item.uid,action});
      if(action==="preview") setSrc(data);
    } catch(e) {fail(String(e));}
    finally {setLoading(false);}
  }
  async function copy(){
    try {await navigator.clipboard.writeText(item.uid); setCopied(true);}
    catch {fail("Выделите UID в карточке и нажмите Ctrl+C");}
  }
  return <aside className="candidate">
    <h2>{item.title}</h2>
    <div className="sample">{src ? <img src={src} alt={item.title}/> :
      <button disabled={loading} onClick={()=>action("preview")}>{loading ? spinner : <Picture/>}Загрузить превью</button>}</div>
    <p>{item.formats.join(" · ") || "Формат не указан"}</p>
    <p>{item.isFree ? "Есть бесплатное предложение" : "Условия указаны на Fab"}</p>
    <code>{item.uid}</code>
    <div className="actions">
      <button className="quiet" onClick={copy}>{copied?<Check/>:<Clipboard/>}{copied?"Скопировано":"Копировать UID"}</button>
      <button className="quiet" onClick={()=>action("open")}><ExternalLink/>Fab</button>
    </div>
    <button onClick={()=>save(item)}><Activity/>Сохранить в журнале</button>
  </aside>;
}

function SearchPane({kind,save,fail}){
  const [query,setQuery]=useState("");
  const [format,setFormat]=useState("");
  const [free,setFree]=useState(false);
  const [data,setData]=useState(null);
  const [selected,select]=useState(null);
  const [busy,setBusy]=useState(false);
  const [offset,setOffset]=useState(0);
  const list=useRef(null);
  const [,title,,example]=kinds.find(k=>k[0]===kind);
  async function search(start,term=query) {
    if (!term.trim() || busy) return;
    setBusy(true);
    try {
      const payload=await invoke("fab_find",{query:term.trim(),kind,format,free,offset:start});
      setData(payload); select(payload.results[0]); setOffset(start);
      list.current?.scrollTo(0,0);
    } catch(e) {fail(String(e));}
    finally {setBusy(false);}
  }
  function clear(){ setData(null); select(null); }
  return <section className="searchPane">
    <h1>{title} Megascans</h1>
    <form className="search" onSubmit={e=>{e.preventDefault();search(0);}}>
      <div className="query"><Search/><input required disabled={busy} type="search" aria-label="Название на английском" maxLength="500"
        placeholder={"Название на английском, например "+example} value={query} onChange={e=>{setQuery(e.target.value);clear();}}/></div>
      {kind!=="brush" && <select disabled={busy} value={format} aria-label="Формат" onChange={e=>{setFormat(e.target.value);clear();}}>
        <option value="">Все форматы</option>{(kind==="mesh"?["fbx","gltf","glb"]:["texture-set","gltf"]).map(f=><option value={f} key={f}>{f.toUpperCase()}</option>)}
      </select>}
      <label className="tick"><input disabled={busy} type="checkbox" checked={free} onChange={e=>{setFree(e.target.checked);clear();}}/>Бесплатные</label>
      <button disabled={busy || !query.trim()} className="primary">{busy ? spinner : "Найти"}</button>
    </form>
    {!data ? <div className="empty"><Database/><h2>Поиск по локальным названиям</h2><p>Картинки загружаются только по запросу для выбранной карточки.</p>
      <button disabled={busy} onClick={()=>{setQuery(example);search(0,example);}}><Search/>{example}</button></div>
    : data.matches===0 ? <div className="empty"><h2>Совпадений нет</h2><p>Попробуйте начало английского слова или снимите фильтры.</p>{!data.index.complete && <p>Индекс ещё не полный.</p>}</div>
    : <div className="results">
      <div className="pages">
        <div className="line"><span>{number(offset+1)}–{number(offset+data.results.length)} из {number(data.matches)}</span>
          <div className="actions">
            <button aria-label="Назад" disabled={busy || offset===0} onClick={()=>search(offset-30)}><ChevronLeft/></button>
            <button aria-label="Далее" disabled={busy || offset+30>=data.matches} onClick={()=>search(offset+30)}><ChevronRight/></button>
          </div>
        </div>
        <div className="hits" ref={list}>{data.results.map(item=>
          <button key={item.uid} aria-pressed={selected?.uid===item.uid} onClick={()=>select(item)}>
            <span>{item.title}</span><code>{item.uid.slice(0,8)}</code>
          </button>)}</div>
      </div>
      {selected && <Candidate key={selected.uid} item={selected} save={save} fail={fail}/>}
    </div>}
  </section>;
}

export default function App(){
  const [tab,setTab]=useState("assets");
  const [space,setSpace]=useState(null);
  const [asset,setAsset]=useState("");
  const [kind,setKind]=useState("material");
  const [status,setStatus]=useState(null);
  const [indexBusy,setIndexBusy]=useState(false);
  const [working,setWorking]=useState("");
  const [log,setLog]=useState([]);
  const [error,fail]=useState("");
  const serial=useRef(0);
  const items=space?.assets || [];
  const item=items.find(a=>a.id===asset)||items.find(a=>a.profile==="container")||items[0];
  const add=entry=>setLog(list=>[{...entry,time:new Date().toLocaleTimeString("ru-RU")},...list].slice(0,60));
  async function read(){ try {setSpace(await invoke("workspace"));} catch(e){fail(String(e));} }
  async function control(action){
    const id=++serial.current;
    if(action!=="status") setIndexBusy(true);
    try {
      const data=await invoke("catalog",{action});
      if(id===serial.current) setStatus(data);
      if(!["auto","status"].includes(action)) add({title:action==="pause"?"Пауза индекса":"Обновление Megascans",result:number(data.indexed)+" названий в каталоге"});
    } catch(e){fail(String(e));}
    finally {if(action!=="status") setIndexBusy(false);}
  }
  useEffect(()=>{read();control("auto");},[]);
  const poll = status?.running || status?.started;
  useEffect(()=>{
    if(!poll || indexBusy) return;
    const t=setTimeout(()=>control("status"),4000);
    return ()=>clearTimeout(t);
  },[status,indexBusy,poll]);
  async function run(job){
    if(working) return;
    const title=stages[job.stage]+" · "+job.asset;
    setWorking(title); fail(""); setTab("log");
    try {add({title,result:await invoke("run_job",{job})}); await read();}
    catch(e){add({title,result:String(e),failed:true});}
    finally {setWorking("");}
  }
  return <div className="shell">
    <header>
      <div className="brand"><img src={mark} alt=""/>AssetFactory</div>
      <nav aria-label="Разделы">{[["assets","Ассеты",Boxes],["fab","Megascans",Layers3],["log","Журнал",Activity]].map(([id,title,Icon])=>
        <button key={id} aria-current={tab===id?"page":undefined} onClick={()=>setTab(id)}><Icon/>{title}{id==="log" && (working ? spinner : log.length>0 && <small>{log.length}</small>)}</button>)}</nav>
      <span className="path" title={space?.root}>{space?.root}</span>
      <button className="quiet settings" onClick={()=>invoke("settings").catch(e=>fail(String(e)))} title="Открыть config.local.toml в Блокноте"><Settings2/>Пути к программам</button>
    </header>
    <aside className="rail">
      {tab==="fab" ? <>
        <h2>Тип ресурса</h2>
        {kinds.map(([key,title,Icon])=><button key={key} aria-pressed={kind===key} onClick={()=>setKind(key)}><Icon/>{title}<small>{number(status?.byType?.[databaseKind(key)])}</small></button>)}
      </> : <>
        <div className="line"><h2>Библиотека</h2><button className="quiet" onClick={read} aria-label="Перечитать манифесты"><RefreshCw/></button></div>
        <div className="library">{items.map(a=><button key={a.id} onClick={()=>{setAsset(a.id);setTab("assets");}} aria-pressed={item?.id===a.id && tab==="assets"}>
          {a.exported ? <FileBox/> : <Box/>}<span>{label(a)}<code>{a.id}</code></span>
        </button>)}</div>
      </>}
      <Index status={status} busy={indexBusy} control={control}/>
    </aside>
    <main>
      {error && <div role="alert"><CircleAlert/><span>{error}</span><button aria-label="Закрыть" onClick={()=>fail("")}><X/></button></div>}
      <div className="assetTab" hidden={tab!=="assets"}>{item ? <Asset key={item.id} item={item} recipes={space.recipes} run={run} working={working} fail={fail}/> :
        <p>{space?"В папке assets нет манифестов":"Читаю проект…"}</p>}</div>
      <div hidden={tab!=="fab"}><SearchPane key={kind} kind={kind} fail={fail} save={a=>{add({title:a.title,result:a.fabUrl});setTab("log");}}/></div>
      {tab==="log" && <section className="log">
        <h1>Журнал сеанса</h1>
        <div role="status">{working && <p>{spinner} {working}</p>}</div>
        {!log.length && !working && <div className="empty"><Activity/><h2>Здесь появятся результаты операций</h2>
          <button onClick={()=>setTab("assets")}>К сборке</button></div>}
        {log.map((entry,i)=><article key={i} className={entry.failed?"failed":""}>
          <div className="line"><h2>{entry.failed?"Ошибка · ":""}{entry.title}</h2><small>{entry.time}</small></div>
          <pre>{entry.result}</pre></article>)}
      </section>}
    </main>
  </div>;
}
