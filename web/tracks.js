'use strict';

(function() {
  const clamp = (value, max) => Math.max(0, Math.min(value, max));
  const pad = n => String(n).padStart(2, '0');
  function clock(sec, decimal = true) {
    const tenths = Math.round(sec * 10);
    return `${pad(Math.floor(tenths / 600))}:${pad(Math.floor(tenths / 10) % 60)}` +
      (decimal ? `.${tenths % 10}` : '');
  }
  function node(parent, tag, name, text) {
    const el = document.createElement(tag);
    el.className = name;
    if (tag === 'button') el.type = 'button';
    if (text != null) el.textContent = text;
    parent.append(el);
    return el;
  }
  function label(el, text) {
    el.title = text;
    el.setAttribute('aria-label', text);
    return el;
  }

  // One column per output interval. Read real source peaks only, including
  // both sides of a loop boundary. Missing samples stay blank.
  function waveform(canvas, data, start, span, gain, loop = 0) {
    const {peaks, peakDuration, duration, beats} = data;
    const count = peaks?.length || 0;
    const extent = peakDuration ?? duration;
    const w = canvas.width = Math.min(8192, Math.ceil(canvas.clientWidth));
    const h = canvas.height = 32;
    if (!w || !(span > 0)) return;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = getComputedStyle(canvas).color;
    function peak(a, b) {
      let value = 0;
      const last = Math.min(count, Math.ceil(b * count / extent));
      for (let i = Math.floor(a * count / extent); i < last; i++) value = Math.max(value, +peaks[i] || 0);
      return value;
    }
    if (gain > 0 && extent > 0 && count) {
      const step = span / w;
      for (let x = 0; x < w; x += 2) {
        const from = start + x * step;
        const a = loop ? from % loop : from;
        const b = a + Math.min(2, w - x) * step;
        let value = peak(a, b);
        if (loop && b > loop) value = Math.max(value, peak(0, b - loop));
        const size = Math.round(clamp(value * gain, 1) * h);
        if (size) ctx.fillRect(x, Math.floor((h - size) / 2), 1, size);
      }
    }
    if (loop > 0 && beats?.length) {
      ctx.fillStyle = '#fff9';
      for (const beat of beats) {
        if (!(beat >= 0 && beat < loop)) continue;
        for (let pos = (+beat - start + loop) % loop; pos < span; pos += loop) {
          ctx.fillRect(Math.floor(pos * w / span), 0, 1, h);
        }
      }
    }
  }

  function mount(root, handlers) {
    root.classList.add('studio-tracks');
    let model, viewport, sheet, cursor, output, interaction;
    let time = 0, duration = 0, zoom = 1, width = 0, generation = 0;
    const pct = seconds => 100 * seconds / duration + '%';
    const partSpan = part => part.frames / 60 || (part.end - part.start) / (part.speed || 1);

    function seek(seconds) {
      if (!cursor) return;
      time = clamp(+seconds || 0, duration);
      cursor.style.left = pct(time);
      cursor.setAttribute('aria-valuenow', time.toFixed(2));
      output.textContent = `${clock(time)} / ${clock(duration)}`;
      const x = time * sheet.clientWidth / duration;
      if (!interaction && (x < viewport.scrollLeft || x > viewport.scrollLeft + viewport.clientWidth))
        viewport.scrollLeft = x - viewport.clientWidth * .22;
    }
    function scrub(at) {
      seek(at);
      handlers.seek(time);
    }
    function moveAt(lane, index, at) {
      const frame = Math.round(at * 60);
      const last = Math.round(duration * 60);
      if(window.StudioLayers?.lanes.includes(lane))return window.StudioLayers.moveAt(model,lane,index,at);
      if (lane === 'music') return clamp(frame, last - 1) / 60;
      // Snap to the nearest free slot using the same exclusive end frames
      // as the renderer, so a drag cannot put two overlays on top of each other.
      const span = item => Math.round((item.end - item.start) * 60);
      const item = model.overlays[index], length = span(item);
      const others = model.overlays.filter((_, i) => i !== index).sort((a,b) => a.at - b.at);
      let left = 0, nearest = Math.round(item.at * 60);
      for (const other of [...others, null]) {
        const right = other ? Math.round(other.at * 60) : last;
        if (right - left >= length) {
          const start = Math.max(left, Math.min(frame, right - length));
          if (Math.abs(start - frame) < Math.abs(nearest - frame)) nearest = start;
        }
        if (other) left = right + span(other);
      }
      return nearest / 60;
    }
    function selectAndSeek(lane, index, at) {
      handlers.select(lane, index);
      scrub(at);
    }

    function pointerDown(event) {
      if (interaction || event.button !== 0 || !event.isPrimary) return;
      const block = event.target.closest('.trk-block');
      if (!block && event.target.closest('button')) return;
      const lane = block?.dataset.lane;
      const index = Number(block?.dataset.index);
      const draggable = lane && !block.classList.contains('trk-sound');
      const rect = viewport.getBoundingClientRect();
      const seconds = x => clamp((x - rect.left + viewport.scrollLeft) * duration / sheet.clientWidth, duration);
      const down = seconds(event.clientX);
      const from = +(block?.dataset.at || 0);
      const target = viewport;
      let to = index, at = from, dragging = false, line, frame, x = event.clientX;
      function update() {
        const delta = seconds(x) - down;
        if (!lane) return scrub(seconds(x));
        if (!draggable || !dragging) return;
        if (lane === 'main') {
          to = index;
          model.parts.forEach((part, i) => {
            const mid = part.offset + partSpan(part) / 2;
            if (i < index && seconds(x) < mid) to = Math.min(i, to);
            if (i > index && seconds(x) > mid) to = Math.max(i, to);
          });
          const dest = model.parts[to];
          line.style.left = pct(dest.offset + (to > index ? partSpan(dest) : 0));
          line.hidden = to === index;
        } else {
          at = moveAt(lane, index, from + delta);
          block.style.left = pct(at);
          if (lane === 'music') block.style.width = pct(duration - at);
        }
      }
      function autoScroll() {
        const edge = x < rect.left + 20 ? -8 : x > rect.right - 20 ? 8 : 0;
        if (edge) {
          target.scrollLeft += edge;
          update();
        }
        frame = requestAnimationFrame(autoScroll);
      }
      function move(e) {
        if (event.pointerId !== e.pointerId) return;
        x = e.clientX;
        if (!dragging && Math.abs(x - event.clientX) >= 4) {
          dragging = true;
          if (draggable) block.classList.add('trk-moving');
          if (lane === 'main') line = node(sheet, 'i', 'trk-drop');
          frame = requestAnimationFrame(autoScroll);
        }
        update();
      }
      function end(e) {
        if (e && e.pointerId !== event.pointerId) return;
        cancelAnimationFrame(frame);
        target.removeEventListener('pointermove', move);
        target.removeEventListener('pointerup', end);
        target.removeEventListener('lostpointercapture', end);
        if (target.hasPointerCapture(event.pointerId)) target.releasePointerCapture(event.pointerId);
        interaction = null;
        line?.remove();
        block?.classList.remove('trk-moving');
        if (!lane) return;
        if (e?.type !== 'pointerup') {
          block.style.left = pct(from);
          if (lane === 'music') block.style.width = pct(duration - from);
          return;
        }
        if (dragging && draggable && lane === 'main' && to !== index) handlers.reorder(index, to);
        else if (dragging && draggable && lane !== 'main') handlers.move(lane, index, at);
        else selectAndSeek(lane, index, window.StudioLayers?.lanes.includes(lane)?from:down);
      }
      interaction = end;
      event.preventDefault();
      target.setPointerCapture(event.pointerId);
      target.addEventListener('pointermove', move);
      target.addEventListener('pointerup', end);
      target.addEventListener('lostpointercapture', end);
      if (!lane) scrub(down);
    }

    function render(next, anchor = null) {
      interaction?.();
      const previousScroll = viewport?.scrollLeft || 0;
      const version = ++generation;
      root.replaceChildren();
      model = next;
      duration = +model.duration || 1;
      const bar = node(root, 'div', 'trk-bar');
      output = node(bar, 'span', 'trk-clock');
      node(bar, 'span', 'trk-help', t('拖动主片排序 · 拖动画中画或配乐定位', 'Drag clips to reorder · Drag overlays or music to reposition'));
      function zoomButton(text, hint, value) {
        const btn = label(node(bar, 'button', 'trk-zoom', text), hint);
        btn.disabled = value < 1 || value > 32;
        btn.onclick = () => {
          const left = time * sheet.clientWidth / duration - viewport.scrollLeft;
          zoom = value;
          render({...model, time}, clamp(left, viewport.clientWidth));
        };
      }
      zoomButton('−', t('缩小','Zoom out'), zoom / 2);
      zoomButton(zoom + '×', t('适应窗口','Fit timeline'), 1);
      zoomButton('+', t('放大','Zoom in'), zoom * 2);
      const body = node(root, 'div', 'trk-body');
      const labels = node(body, 'div', 'trk-labels');
      node(labels, 'span', 'trk-units', t('分 : 秒', 'Min : Sec'));
      viewport = node(body, 'div', 'trk-view');
      viewport.onpointerdown = pointerDown;
      sheet = node(viewport, 'div', 'trk-sheet');
      sheet.style.width = `${100 * zoom}%`;
      const ruler = node(sheet, 'div', 'trk-ruler');
      const scale = sheet.clientWidth / duration;
      const tick = [0.5,1,2,5,10,15,30,60,120,300,600,1800,3600].find(n => n * scale >= 60) || duration;
      for (let i = 0; i < duration; i += tick) {
        const mark = node(ruler, 'span', 'trk-tick', clock(i, tick < 1));
        mark.style.left = pct(i);
      }
      sheet.style.setProperty('--grid', pct(tick / 2));
      function lane(id, caption, kind, empty) {
        const header = node(labels, 'div', 'trk-name trk-' + id);
        node(header, 'b', '', id);
        node(header, 'span', '', caption);
        const row = node(sheet, 'div', 'trk-row trk-' + id);
        if (empty) {
          const add = node(row, 'button', 'trk-add', '+ ' + caption);
          add.onclick = () => handlers.add(kind);
        }
        return row;
      }
      const main = lane('V1', t('主片','Video'), 'main', !model.parts.length);
      const overlay = lane('V2', t('画中画','Overlay'), 'overlay', !model.overlays.length);
      const sound = lane('A1', t('原声','Game'), 'main');
      const music = lane('A2', t('配乐','Music'), 'music', !model.music);

      function clip(row, lane, index, at, length, name) {
        const selected = model.selection?.lane === lane && model.selection.index === index;
        const el = label(node(row, 'button', 'trk-block'), `${name} · ${clock(at)} – ${clock(at + length)}`);
        Object.assign(el.dataset, {lane, index, at});
        el.style.left = pct(at);
        el.style.width = pct(Math.min(length, duration - at));
        el.setAttribute('aria-pressed', String(selected));
        el.onclick = e => { if (e.detail === 0) selectAndSeek(lane, index, at); };
        el.onkeydown = e => {
          if (!e.altKey || !['ArrowLeft','ArrowRight'].includes(e.key)) return;
          e.preventDefault();
          const dir = e.key === 'ArrowLeft' ? -1 : 1;
          if (lane === 'main') {
            const dest = clamp(index + dir, model.parts.length - 1);
            if (dest !== index) handlers.reorder(index, dest);
          } else handlers.move(lane, index, moveAt(lane, index, at + dir * .5));
        };
        return el;
      }
      function cover(el, part, title) {
        const img = node(el, 'img', 'trk-cover');
        img.alt = '';
        img.draggable = false;
        img.src = '/thumb/' + encodeURIComponent(part.id);
        node(el, 'span', 'trk-title', title);
      }
      function audio(el, data, start, span, gain, loop) {
        if (!data?.peaks?.length || !gain)
          node(el, 'span', 'trk-empty', gain ? t('无波形','No waveform') : t('静音','Muted'));
        if (data) waveform(node(el, 'canvas', 'trk-wave'), data, start, span, gain, loop);
      }
      if (model.intro && model.parts[0]?.offset) {
        const intro = node(main, 'span', 'trk-intro', t('片头', 'Intro'));
        intro.style.width = pct(model.parts[0].offset);
      }
      model.parts.forEach((p, i) => {
        const length = partSpan(p);
        const title = `${i+1} · ${p.speed || 1}× · ${p.title}`;
        const el = clip(main, 'main', i, p.offset, length, title);
        cover(el, p, title);
        if (p.overlap > 0) {
          const seam = node(el, 'span', 'trk-seam');
          seam.style.width = `${100 * p.overlap / (length * 60)}%`;
          seam.title = p.transition || model.transition;
        }
        const src = clip(sound, 'main', i, p.offset, length, p.title);
        src.classList.add('trk-sound');
        const gain = (p.volume ?? 100) * (model.gameVolume ?? 100) / 10000;
        const draw = data => {
          if (generation === version) audio(src, data, p.start, p.end - p.start, gain);
        };
        if (gain) handlers.wave(p.id).then(draw, () => draw(null));
        else draw(null);
      });
      model.overlays.forEach((p, i) => {
        const el = clip(overlay, 'overlay', i, p.at, Math.round((p.end - p.start) * 60) / 60, p.title);
        cover(el, p, p.title);
      });
      if (model.music) {
        const m = model.music, at = model.musicAt || 0;
        const el = clip(music, 'music', 0, at, duration - at, m.name);
        audio(el, m, model.musicStart || 0, duration - at, (model.musicVolume ?? 100) / 100, m.duration);
      }
      const tools=window.StudioLayers;
      if(tools)for(const [key,code,title] of [
        ['keyframes','K1',t('镜头','Camera')],['captions','T1',t('字幕','Text')],['effects','A3',t('音效','SFX')]
      ]){
        if(!model[key]?.length)continue;
        const row=lane(code,title,key,false);
        model[key].forEach((item,i)=>{
          const at=item.start??item.at;
          const name=key==='captions'?item.text:key==='effects'?tools.soundName(item.sound):Math.round(item.zoom*100)+'%';
          const span=key==='captions'?item.end-at:key==='effects'?tools.sounds[item.sound]:0;
          const el=clip(row,key,i,at,span,name);
          if(key==='keyframes')el.style.left='clamp(0px,calc('+pct(at)+' - 7px),calc(100% - 14px))';
          else node(el,'span','trk-fx-name',name);
        });
      }
      cursor = label(node(sheet, 'div', 'trk-cursor'), t('播放头', 'Playhead'));
      cursor.tabIndex = 0;
      cursor.setAttribute('role', 'slider');
      cursor.setAttribute('aria-valuemin', '0');
      cursor.setAttribute('aria-valuemax', duration);
      cursor.onkeydown = e => {
        const step = e.shiftKey ? 1 : 1/60;
        const at = {Home:0, End:duration, ArrowLeft:time-step, ArrowRight:time+step}[e.key];
        if (typeof at === 'number') {
          e.preventDefault();
          scrub(at);
        }
      };
      viewport.scrollLeft = anchor === null ? previousScroll : time * scale - anchor;
      width = root.clientWidth;
      seek(model.time);
    }
    new ResizeObserver(() => {
      if (model && root.clientWidth > 0 && width !== root.clientWidth) render({...model, time});
    }).observe(root);
    function clear() {
      interaction?.();
      generation++;
      model = cursor = viewport = sheet = output = null;
      time = 0;
      zoom = 1;
      root.replaceChildren();
    }
    return {render, seek, clear};
  }
  window.StudioTracks = {mount};
})();
