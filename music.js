// JXA data API only. Never use UI scripting or enumerate a whole library.
function run([from,to,cap,playlist]) {
  const t=Application('Music').playlists.byName(playlist).tracks
  const key=s=>s.normalize('NFKC').trim().toLowerCase()
  const matches=(title,label)=>key(title)===key(label)||key(title).replace(/\s*\(feat\.[^)]+\)$/,'')===key(label)
  const out=[]
  for(let i=0;i<Number(cap);i++){
    const r=t[i], title=r.name()
    if(!out.length && !matches(title,from)) continue
    if(out.length && matches(title,from)) throw Error('duplicate start')
    out.push({position:i+1,title,artist:r.artist(),album:r.album(),seconds:Math.round(r.duration()),apple:r.persistentID(),favorite:r.favorited()})
    if(matches(title,to)) return JSON.stringify(out)
  }
  throw Error('anchors not found within cap')
}
