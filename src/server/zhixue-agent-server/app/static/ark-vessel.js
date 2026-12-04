(() => {
  const startYaw = -0.74;
  const startPitch = 0.36;

  function shade(hex, level) {
    const rgb = [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16));
    const channels = rgb.map(value => Math.round(level > 1 ? value + (255 - value) * (level - 1) : value * level));
    return "rgb(" + channels.join(",") + ")";
  }

  function vessel(look) {
    const faces = [];
    const lines = [];
    const face = (points, color) => faces.push({ points, color });
    const line = (points, color, width = 1) => lines.push({ points, color, width });
    const paint = look.paint || "#1f635e";
    const cloth = look.sails || "#f6edcf";
    const wide = look.hull ? 1.31 : 1;
    const length = look.hull ? 1.14 : 1;
    const trim = "#d8bd82";
    const stations = [
      [-1.80, .35, .43], [-1.58, .61, .34], [-.95, .78, .24], [-.12, .82, .17],
      [.70, .68, .21], [1.35, .40, .38], [1.88, .035, .68],
    ];
    const ring = (sign, width, lift) => stations.map(([z, w, y]) => [sign * w * width * wide, y + lift, z * length]);
    const left = ring(-1, 1, 0);
    const right = ring(1, 1, 0);
    for (const sign of [-1, 1]) {
      const upper = sign < 0 ? left : right;
      const stripe = ring(sign, 1, -.064);
      const mid = ring(sign, .82, -.36);
      const keel = ring(sign, .23, -.62);
      for (let n = 0; n < stations.length - 1; n += 1) {
        face([upper[n],upper[n+1],stripe[n+1],stripe[n]], trim);
        face([stripe[n],stripe[n+1],mid[n+1],mid[n]], paint);
        face([mid[n],mid[n+1],keel[n+1],keel[n]], shade(paint, .70));
      }
      line(upper, "#f9dfa7", 1.4);
    }
    face([left[0],right[0],[right[0][0]*.35,-.19,right[0][2]],[left[0][0]*.35,-.19,left[0][2]]], shade(paint, .78));
    for (let n = 0; n < left.length - 1; n += 1) {
      face([left[n], right[n], right[n+1], left[n+1]], n % 2 ? "#be9d6f" : "#c6a879");
      line([left[n],right[n]], "#937552", .6);
    }
    for (const x of [-.32,-.16,0,.16,.32]) {
      line([[x*wide,.37,-1.67*length],[x*wide,.24,-.89*length],[x*wide,.18,.04],[x*.7*wide,.27,.94]], "#957758", .7);
    }
    function box(x1, x2, y1, y2, z1, z2, color) {
      const a = [x1,y1,z1], b = [x2,y1,z1], c = [x2,y1,z2], d = [x1,y1,z2];
      const e = [x1,y2,z1], f = [x2,y2,z1], g = [x2,y2,z2], h = [x1,y2,z2];
      face([a,b,f,e], color); face([b,c,g,f], color); face([c,d,h,g], color);
      face([d,a,e,h], color); face([e,f,g,h], shade(color, 1.2));
    }
    box(-.29*wide,.29*wide,.34,.52,-1.42*length,-.91*length,"#776d53");
    box(-.36*wide,.36*wide,.52,.58,-1.48*length,-.86*length,"#b99d74");
    if (look.hull) {
      box(-.43,.43,.53,.91,-1.47,-.94,"#587d71");
      box(-.52,.52,.91,.98,-1.53,-.87,"#d5c193");
      line([[-.35,.72,-.93],[.35,.72,-.93]],"#e0ead8",2.1);
    }
    function sail(z, bottom, height, length, camber) {
      const edge = (t, u) => [Math.sin(u*Math.PI)*camber*(1-t*.7),
        bottom + height*t + Math.sin(u*Math.PI)*.09*(1-t), z + length*(1-t)*u];
      for (let row = 0; row < 7; row += 1) {
        for (let col = 0; col < 7; col += 1) {
          const t0 = row/7, t1 = (row+1)/7, u0 = col/7, u1 = (col+1)/7;
          face([edge(t0,u0),edge(t0,u1),edge(t1,u1),edge(t1,u0)], shade(cloth, .96 + col/115));
        }
      }
      for (const u of [0,.33,.66,1]) {
        line(Array.from({length: 8}, (_, i) => edge(i/7,u)), shade(cloth, .70), u === 0 || u === 1 ? 1.2 : .5);
      }
      line(Array.from({length: 8}, (_, i) => edge(0,i/7)), "#b99b6f", 1.2);
    }
    const mastTop = look.hull ? 3.37 : 3.07;
    const mastZ = .14;
    box(-.032,.032,.18,mastTop,mastZ-.032,mastZ+.032,"#725a3e");
    sail(mastZ,.83,mastTop-.96,-1.68*length,.36*wide);
    sail(1.80*length,.83,2.0,mastZ-1.80*length,.23*wide);
    line([[0,mastTop,mastZ],[0,.68,1.9*length]],"#947653",.75);
    line([[0,mastTop,mastZ],[0,.45,-1.80*length]],"#a58862",.68);
    if (look.flag) {
      face([[0,mastTop,mastZ],[.14,mastTop-.02,-.15],[-.03,mastTop-.12,-.57],
        [.12,mastTop-.23,-.39],[0,mastTop-.24,mastZ]], look.flag);
    }
    if (look.lamp) {
      box(-.08,.08,.64,.73,1.55*length,1.70*length,"#454d43");
      box(-.062,.062,.73,.91,1.57*length,1.68*length,look.lamp);
      box(-.09,.09,.91,.97,1.54*length,1.70*length,"#585950");
    }
    return { faces, lines };
  }

  function mount(canvas, interactive = false) {
    const context = canvas.getContext("2d");
    let mesh = vessel({});
    let yaw = startYaw, pitch = startPitch, queued = false, drag = null;

    function draw() {
      queued = false;
      const { width, height } = canvas.getBoundingClientRect();
      if (!context || !width || !height) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (canvas.width !== Math.round(width*dpr) || canvas.height !== Math.round(height*dpr)) {
        canvas.width = Math.round(width*dpr);
        canvas.height = Math.round(height*dpr);
      }
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      context.clearRect(0, 0, width, height);
      const scale = Math.min(width/5.05,height/4.65) * (interactive ? .97 : .90);
      const cx = width*.50, cy = height*.53;
      const cos = Math.cos(yaw), sin = Math.sin(yaw), up = Math.cos(pitch), down = Math.sin(pitch);
      function project([x, y, z]) {
        const side = x*cos + z*sin;
        const forward = z*cos - x*sin;
        const vertical = y - 1.24;
        const depth = vertical*down + forward*up;
        const perspective = 19/(19-depth);
        return [cx + side*scale*perspective, cy - (vertical*up-forward*down)*scale*perspective, depth];
      }
      const [shadowX, shadowY] = project([0,-.48,0]);
      context.save();
      context.translate(shadowX, shadowY);
      context.scale(1,.24);
      const glow = context.createRadialGradient(0,0,scale*.20,0,0,scale*1.9);
      glow.addColorStop(0,"#33665854");
      glow.addColorStop(1,"#33665800");
      context.fillStyle = glow;
      context.fillRect(-scale*2,-scale*2,scale*4,scale*4);
      context.restore();

      const surfaces = [
        ...mesh.faces.map(surface => ({...surface, fill: true})),
        ...mesh.lines,
      ].map(surface => {
        const points = surface.points.map(project);
        return {...surface, points, order: points.reduce((sum,point) => sum + point[2],0)/points.length + (surface.fill ? 0 : .023)};
      }).sort((a,b) => a.order-b.order);
      for (const { points, color, width: stroke, fill } of surfaces) {
        context.beginPath();
        context.moveTo(points[0][0],points[0][1]);
        for (const [x,y] of points.slice(1)) context.lineTo(x,y);
        if (fill) {
          context.closePath();
          const [a,b,c] = points;
          const orientation = (b[0]-a[0])*(c[2]-a[2]) - (c[0]-a[0])*(b[2]-a[2]);
          context.fillStyle = shade(color.startsWith("#") ? color : rgbToHex(color),
            .94 + .13*Math.tanh(Math.abs(orientation)/12));
          context.strokeStyle = context.fillStyle;
          context.lineWidth = .5;
          context.fill(); context.stroke();
        } else {
          context.strokeStyle = color;
          context.lineWidth = stroke;
          context.lineJoin = "round";
          context.stroke();
        }
      }
    }
    function rgbToHex(value) {
      return "#" + value.match(/\d+/g).map(channel => Number(channel).toString(16).padStart(2,"0")).join("");
    }
    function refresh() {
      if (!queued) {
        queued = true;
        requestAnimationFrame(draw);
      }
    }
    if (interactive) {
      canvas.addEventListener("pointerdown", event => {
        if (!event.isPrimary || event.button !== 0) return;
        canvas.focus({ preventScroll: true });
        canvas.setPointerCapture(event.pointerId);
        drag = { x: event.clientX, y: event.clientY };
      });
      canvas.addEventListener("pointermove", event => {
        if (!drag || !canvas.hasPointerCapture(event.pointerId)) return;
        yaw += (event.clientX-drag.x)*.012;
        pitch = Math.min(.88, Math.max(.12, pitch - (event.clientY-drag.y)*.009));
        drag = { x: event.clientX, y: event.clientY };
        refresh();
      });
      canvas.addEventListener("lostpointercapture", () => { drag = null; });
      canvas.addEventListener("keydown", event => {
        const shifts = {ArrowLeft:[-.16,0],ArrowRight:[.16,0],ArrowUp:[0,.09],ArrowDown:[0,-.09]};
        if (!Object.hasOwn(shifts,event.key)) return;
        event.preventDefault();
        yaw += shifts[event.key][0];
        pitch = Math.min(.88,Math.max(.12,pitch+shifts[event.key][1]));
        refresh();
      });
    }
    new ResizeObserver(refresh).observe(canvas);
    refresh();
    return {
      show(look) { mesh = vessel(look); refresh(); },
      reset() { yaw = startYaw; pitch = startPitch; refresh(); },
    };
  }

  window.ArkVessel = { mount };
})();
