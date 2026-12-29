'use strict';

// A revision only identifies a library within the lifetime of one service.
// The UI keeps a single ordered list. Unchanged rows retain their object
// identity so thumbnail nodes and the weak search cache can be reused.
(() => {
  const unique = rows => {
    const byId = new Map();
    for (const row of rows) {
      if (!row || typeof row.id !== 'string' || !row.id || byId.has(row.id)) return null;
      byId.set(row.id, row);
    }
    return byId;
  };
  function merge(previous, packet) {
    if (!Number.isSafeInteger(packet?.revision) || packet.revision < 0 || !Array.isArray(packet.clips)) return null;
    const changed = unique(packet.clips);
    if (!changed) return null;
    if (packet.base == null) return packet;
    if (!previous || packet.epoch !== previous.epoch || !packet.epoch ||
        packet.base !== previous.revision || packet.revision < packet.base || !Array.isArray(packet.removed)) return null;
    const rows = unique(previous.clips);
    for (const id of packet.removed) {
      if (changed.has(id) || !rows.delete(id)) return null;
    }
    for (const [id, row] of changed) rows.set(id, row);
    let result;
    if (packet.order != null) {
      const order = packet.order;
      if (!Array.isArray(order) || order.length !== rows.size || new Set(order).size !== rows.size) return null;
      result = order.map(id=>rows.get(id));
      if (result.some(row=>!row)) return null;
    } else {
      if (packet.removed.length || rows.size !== previous.clips.length) return null;
      result = changed.size ? [...rows.values()] : previous.clips;
    }
    const {order,removed,base,...metadata} = packet;
    return {...previous,...metadata,clips:result};
  }
  function connect(get, publish) {
    let current=null, inflight=null, requested=false, write=0;
    async function pull(){
      do {
        requested=false;
        const generation=write;
        const route='library?view=sync';
        const query=current?.epoch ? '&since='+current.revision+'&epoch='+encodeURIComponent(current.epoch) : '';
        let next=merge(current,await get(route+query));
        if(!next && query) next=merge(null,await get(route));
        if(!next) throw new Error('Invalid library response');
        // A user edit won the race with this request. Fetch once more instead
        // of briefly overwriting a new title or a favorite with its old value.
        if(write!==generation){requested=true;continue;}
        if(!current || next.epoch!==current.epoch || next.revision!==current.revision) {
          publish(next);
          current=next;
        }
      }while(requested);
    }
    function refresh(){
      if(inflight){requested=true;return inflight;}
      inflight=pull().finally(()=>{inflight=null;});
      return inflight;
    }
    return {refresh,edited(){write++;},stale(info){
      return !current || current.epoch!==info.epoch || current.revision!==info.revision;
    }};
  }
  // Match whole search terms so "ranked" never finds "unranked" by substring.
  const queueTerms=new Map([['ranked','ranked'],['排位','ranked'],['排位赛','ranked'],
    ['unranked','unranked'],['nonranked','unranked'],['非排位','unranked'],['非排位赛','unranked']]);
  const matchesType=(clip,type)=>clip.game==='apex' && (clip.matchType||'unknown')===type;
  const queueSearch=(clip,term)=>queueTerms.has(term)?matchesType(clip,queueTerms.get(term)):null;
  const exposed={merge,connect,matchesType,queueSearch};
  if(typeof module==='object')module.exports=exposed;
  else window.ClipLibrary=exposed;
})();
