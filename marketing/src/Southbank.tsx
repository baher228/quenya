import { useState } from "react";
import { looks } from "./looks";
import { WaitlistForm } from "./WaitlistForm";
import "./Southbank.css";

const chapters = [
  [4, "Southbank", "1998", "A yellow tee under the concrete. A little colour goes a long way on the South Bank."],
  [3, "Private view", "18:30", "Soft tailoring for a room full of sharp opinions. Start with the brown wool and let the blue shirt show."],
  [2, "Basement set", "02:15", "Black on black, with a flash of camouflage underneath. Keep the shoes sharp."],
] as const;

function Undercroft() {
  return <svg aria-hidden="true" viewBox="0 0 900 760" preserveAspectRatio="xMidYMid slice" className="sb-etch">
    <defs>
      <pattern id="sb-lines" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(34)">
        <rect width="5" height="5" fill="#281e15"/><path d="M0 0V5 M2 0V4" stroke="#e6bf87" strokeWidth=".9"/>
      </pattern>
      <pattern id="sb-brick" width="34" height="14" patternUnits="userSpaceOnUse">
        <rect width="34" height="14" fill="url(#sb-lines)"/><path d="M0 0H34V14M17 0V7M0 7H34" stroke="#302014"/>
      </pattern>
      <linearGradient id="sb-sky" x2="0" y2="1"><stop stopColor="#825c39"/><stop offset="1" stopColor="#f3d7a3"/></linearGradient>
      <g id="sb-column" stroke="#22190e" strokeWidth="2">
        <path fill="url(#sb-lines)" d="M-145 0H145V29L43 104 36 530H-36L-43 104 -145 29Z"/>
        <path fill="#231a12" d="M-43 104L6 126 9 530H-36Z M-145 29H145L6 126Z"/>
        {Array.from({length:13},(_,i)=><path key={i} stroke="#e3c18b" strokeWidth=".7" d={`M${-38+i*3} 119v404M${-132+i*6} 35l${127-i*6} 83`}/>)}
      </g>
    </defs>
    <rect width="900" height="760" fill="url(#sb-sky)"/>
    <g stroke="#483421" strokeWidth="1">
      {Array.from({length:65},(_,i)=><path key={i} d={`M0 ${i*8}L900 ${i*8-40}`} opacity=".35"/>)}
      <path d="M0 510V351L205 301V382L460 320V395L800 260V164L900 136V530Z" fill="url(#sb-brick)"/>
      {Array.from({length:26},(_,i)=><path key={i} d={`M${i*36} 440v-33h22v33z`} fill="#392b1e"/>)}
      <path d="M0 478H900V760H0" fill="#36271c"/>
      {Array.from({length:65},(_,i)=><path stroke="#dfc093" opacity=".64" key={i} d={`M440 478L${i*38-800} 760M0 ${478+i*i*.07}h900`}/>)}
      <path d="M0 0H900V60L402 325 0 279Z" fill="#201810"/>
      {Array.from({length:92},(_,i)=><path key={i} d={`M${i*17-300} 0L402 325`} stroke="#dcb685" opacity=".45"/>)}
      <path d="M0 262L650 0H900L0 327Z" fill="url(#sb-lines)"/>
      <use href="#sb-column" transform="translate(435 284) scale(.4)"/>
      <use href="#sb-column" transform="translate(600 157) scale(.7)"/>
      <use href="#sb-column" transform="translate(143 50) scale(1.03)"/>
      <use href="#sb-column" transform="translate(824 -32) scale(1.19)"/>
      <path d="M0 451Q100 452 148 564T470 655L483 760H0Z" fill="url(#sb-lines)"/>
      {Array.from({length:34},(_,i)=><path key={i} stroke="#1d130d" d={`M0 ${451+i*4}Q99 ${452+i*5} 148 ${564+i*4}T470 ${655+i*5}`} fill="none"/>)}
      <path d="M380 760L680 588Q813 580 823 445L900 414V760Z" fill="url(#sb-lines)"/>
      {Array.from({length:30},(_,i)=><path key={i} d={`M${380+i*10} 760L${680+i*6} 588Q${813+i*5} 580 ${823+i*5} 445`} fill="none"/>)}
    </g>
  </svg>;
}

export function Southbank() {
  const [chapter, setChapter] = useState(0);
  const [anchor, setAnchor] = useState<number | null>(null);
  const [variation, setVariation] = useState(0);
  const [id, title, subtitle, note] = chapters[chapter];
  const items = looks[id].layers.map((layer,i) => layer[(variation >> i) & 1]);
  function turn(step:number) {
    setChapter(c => (c + step + chapters.length) % chapters.length);
    setAnchor(null);
    setVariation(0);
  }
  return <main className="sb" id="folio">
    <header><a href="#folio">Quenya</a><span>London　/　Field notes on dress</span><a href="#edition">Join the waitlist ↗</a></header>
    <section className="sb-spread" aria-label="Interactive outfit">
      <div className="sb-prose">
        <small>Plate 0{chapter+1}　 ·　 {looks[id].style}</small>
        <h1 aria-live="polite">{title},<br/><i>{subtitle}</i></h1>
        <p>{note}</p>
        <div className="sb-choice" aria-live="polite">
          {anchor === null ? <i>Choose one piece in the drawing to keep.</i> : <>
            <small>Keeping figure {anchor+1}</small>
            <div>{items[anchor].brand} · {items[anchor].title}　£{items[anchor].price}</div>
            <button onClick={()=>setVariation(v=>v ^ (15 ^ (1 << anchor)))}>Restyle the other three ↗</button>
          </>}
        </div>
        <nav><button onClick={()=>turn(-1)} aria-label="Previous plate">←</button>0{chapter+1} / 03<button onClick={()=>turn(1)} aria-label="Next plate">→</button></nav>
      </div>
      <div className="sb-scene" data-chapter={chapter}>
        <Undercroft/>
        {items.map((item,i)=><button className={'sb-fig sb-f'+i} key={i} onClick={()=>setAnchor(i)} aria-pressed={anchor===i} aria-label={'Keep '+item.title}>
          <img key={item.src} src={item.src} alt=""/><span>Fig. {i+1}</span>
        </button>)}
      </div>
    </section>
    <section className="sb-notes">
      <div><small>Notes on this look</small><h2>One piece<br/><i>sets the tone.</i></h2><p>Tell Quenya what you like. Swipe through new and second-hand finds from UK shops and Vinted, then build around the pieces you keep.</p></div>
      <div>{items.map((item,i)=><button key={i} onClick={()=>setVariation(v=>v^(1<<i))} disabled={anchor===i}>
        <i>0{i+1}</i><img src={item.src} alt=""/><span>{item.brand}<br/>{item.title}</span><span>£{item.price}<br/>{anchor===i?'Kept':'Swap ↔'}</span>
      </button>)}<p aria-live="polite">Sample total　£{items.reduce((n,item)=>n+item.price,0).toLocaleString('en-GB')}</p></div>
    </section>
    <section id="edition" className="sb-end"><div><small>Invitation list</small><h2>Find your<br/><i>own edit.</i></h2><p>We’ll email you when there’s space to try Quenya.</p></div><WaitlistForm/></section>
    <footer><a href="#folio">Q<span>⁂</span></a><i>Quenya　·　London　·　MMXXVI</i><a href="/privacy">Privacy</a><a href="mailto:hello@quenya.co.uk">Correspondence ↗</a></footer>
  </main>
}
