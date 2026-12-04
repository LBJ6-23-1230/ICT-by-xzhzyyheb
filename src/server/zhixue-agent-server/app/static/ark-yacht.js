(() => {
  const startYaw = -1.02;
  const startPitch = .39;
  const brass = "#caa46b";
  const bronze = "#71543a";
  const teak = ["#aa8256", "#c19462", "#b78b5c", "#ca9d6c", "#b48659", "#c39664"];
  const glass = "#224f58";
  const halfTurn = Math.PI;
  const quarterTurn = Math.PI / 2;
  const views = {
    front: [0, 0], rear: [halfTurn, 0],
    left: [quarterTurn, 0], right: [-quarterTurn, 0],
    top: [halfTurn, quarterTurn], bottom: [0, -quarterTurn],
  };

  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const mix = (left, right, amount) => left + (right - left) * amount;
  const interpolate = (left, right, amount) => left.map((value, i) => mix(value, right[i], amount));

  function color(value, fallback) {
    if (/^#[a-f0-9]{6}$/i.test(value)) return value;
    if (/^#[a-f0-9]{3}$/i.test(value)) return "#" + [...value.slice(1)].map(part => part + part).join("");
    return fallback;
  }

  function rgb(hex, light) {
    const channels = [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16));
    return "rgb(" + channels.map(value => Math.round(light <= 1 ? light * value : mix(value, 255, light - 1))).join(",") + ")";
  }

  function blend(first, second, amount) {
    return "#" + [1, 3, 5].map(index => Math.round(mix(parseInt(first.slice(index,index+2),16),
      parseInt(second.slice(index,index+2),16),amount)).toString(16).padStart(2,"0")).join("");
  }

  function luminance(points, strength) {
    const [a, b, c] = points;
    const x = b[0] - a[0], y = b[1] - a[1], z = b[2] - a[2];
    const u = c[0] - a[0], v = c[1] - a[1], w = c[2] - a[2];
    const nx = y*w-z*v, ny = z*u-x*w, nz = x*v-y*u;
    const norm = Math.hypot(nx, ny, nz) || 1;
    const light = Math.abs((nx * .50 + ny * .80 - nz * .32) / norm);
    return clamp(.76 + light*.29 + strength, .58, 1.35);
  }

  function yacht(look) {
    const renderables = [];
    const vertices = [];
    const locations = new Map();
    function add(points, appearance) {
      const indices = points.map(point => {
        const key = point.join(",");
        if (!locations.has(key)) {
          locations.set(key, vertices.length);
          vertices.push(point);
        }
        return locations.get(key);
      });
      const center = [0, 0, 0];
      for (const point of points) {
        for (let axis = 0; axis < 3; axis += 1) center[axis] += point[axis] / points.length;
      }
      renderables.push({ indices, center, depth: 0, order: renderables.length, ...appearance });
    }
    const surface = (points, base, finish = 0) => {
      add(points, { fill: rgb(base, luminance(points, finish)) });
    };
    function line(points, stroke, width = 1) {
      for (let index = 1; index < points.length; index += 1) {
        const from = points[index-1], to = points[index];
        const distance = Math.hypot(...to.map((value, i) => value-from[i]));
        const steps = Math.max(1, Math.ceil(distance / .32));
        for (let step = 0; step < steps; step += 1) {
          add([interpolate(from, to, step/steps), interpolate(from, to, (step+1)/steps)], { stroke, width });
        }
      }
    }
    function box(x0, x1, y0, y1, z0, z1, base) {
      const a = [x0,y0,z0], b = [x1,y0,z0], c = [x1,y0,z1], d = [x0,y0,z1];
      const e = [x0,y1,z0], f = [x1,y1,z0], g = [x1,y1,z1], h = [x0,y1,z1];
      surface([a,b,f,e],base); surface([b,c,g,f],base); surface([c,d,h,g],base);
      surface([d,a,e,h],base); surface([e,f,g,h],base,.02); surface([a,b,c,d],base,-.11);
    }
    function turning([x,y,z], rings, tint, count = 9) {
      const point = ([height,radius], edge) => [x+Math.cos(edge*2*Math.PI/count)*radius,
        y+height,z+Math.sin(edge*2*Math.PI/count)*radius];
      for (let ring = 0; ring < rings.length - 1; ring += 1) {
        for (let edge = 0; edge < count; edge += 1) {
          surface([point(rings[ring],edge), point(rings[ring],edge+1),
            point(rings[ring+1],edge+1), point(rings[ring+1],edge)], Array.isArray(tint) ? tint[ring] : tint);
        }
      }
    }

    const form = look.hullStyle || (look.hull ? "expedition" : "sloop");
    const catamaran = form === "catamaran";
    const cutter = form === "cutter";
    const expedition = form === "expedition";
    const clipper = form === "clipper";
    const schooner = form === "schooner";
    const paint = color(look.paint || look.hull, "#235f5d");
    const trim = look.paintStyle === "trim" ? color(look.paint, brass) : brass;
    const hullColor = look.paintStyle === "trim" ? color(look.hull, "#214b50") : paint;
    const banner = color(look.flag, "#4a857c");
    const sailTone = color(look.sails, "#ede9d7");
    const boot = look.paintStyle === "stripe" ? "#f1d8aa" : "#a16b52";
    const scaleWidth = expedition ? 1.13 : clipper ? .85 : cutter ? .87 : schooner ? 1.08 : 1;
    const scaleLength = clipper ? 1.18 : schooner ? 1.14 : expedition ? 1.04 : cutter ? 1.14 : 1;
    const stations = [
      [-2.17,.40,.56], [-2.02,.59,.56], [-1.72,.73,.54], [-1.29,.81,.50], [-.80,.87,.47],
      [-.29,.90,.44], [.25,.88,.43], [.77,.81,.45], [1.24,.69,.49], [1.63,.53,.56],
      [1.95,.35,.65], [2.20,.17,.78], [2.38,.012,.86],
    ].map(([z,width,height]) => [z*scaleLength,width*scaleWidth,
      clipper ? height+.28*Math.max(0,(z-.85)/1.53)**2 : height]);
    const start = stations[0][0];
    const end = stations.at(-1)[0];
    const positions = stations.map(station => station[0]);

    function profile(z) {
      const index = stations.findIndex(station => station[0] >= z);
      if (index <= 0) return index === 0 ? stations[0] : stations.at(-1);
      const [left, right] = [stations[index-1],stations[index]];
      return interpolate(left,right,(z-left[0])/(right[0]-left[0]));
    }
    function deck(x,z,lift=.0) {
      return [x,profile(z)[2]+lift+.037*(1-Math.abs(x)/(profile(z)[1] || 1)),z];
    }
    const rings = [
      [1,0,trim], [1.017,-.045,hullColor], [1,-.15,hullColor], [.966,-.28,hullColor],
      [.888,-.435,boot], [.864,-.47,"#233d43"], [.717,-.60,"#1e373d"], [.40,-.74,"#20343a"], [.15,-.77,"#263839"],
    ];
    if (look.paintStyle === "gradient") {
      rings[2][2] = blend(hullColor, "#101c2a", .22);
      rings[3][2] = blend(hullColor, "#101c2a", .43);
    }
    if (look.paintStyle === "band") rings[2][2] = "#d5bc91";
    if (look.paintStyle === "waterline") rings[4][2] = "#edf1d5";
    function shell(offset, beam) {
      const ringPoint = (side,z,row) => {
        const [,half,height] = profile(z);
        return [offset+side*half*beam*rings[row][0], height+rings[row][1], z];
      };
      for (const side of [-1,1]) {
        for (let i = 0; i < positions.length-1; i += 1) {
          for (let row = 0; row < rings.length-1; row += 1) {
            const z0 = positions[i], z1 = positions[i+1];
            surface([ringPoint(side,z0,row),ringPoint(side,z1,row),
              ringPoint(side,z1,row+1),ringPoint(side,z0,row+1)], rings[row][2], row === 0 ? .1 : 0);
          }
        }
        line(positions.map(z => ringPoint(side,z,1)), "#e8c685", 1.12);
      }
      for (let row = 0; row < rings.length-1; row += 1) {
        surface([ringPoint(-1,start,row),ringPoint(1,start,row),
          ringPoint(1,start,row+1),ringPoint(-1,start,row+1)], rings[row][2]);
      }
      const last = rings.length-1;
      for (let i = 0; i < positions.length-1; i += 1) {
        const z0 = positions[i], z1 = positions[i+1];
        surface([ringPoint(-1,z0,last),ringPoint(1,z0,last),
          ringPoint(1,z1,last),ringPoint(-1,z1,last)], "#233b3c");
      }
      const keel = [[offset,-.20,1.02],[offset,-.19,-1.19],[offset,-.54,-1.09],[offset,-.52,.48]];
      const spine = band => keel.map(([x,y,z]) => [x+band*beam,y,z]);
      surface(spine(-.055),"#315052"); surface(spine(.055),"#315052");
      const rudder = [[offset-.045,.05,start+.14],[offset-.045,-.41,start+.09],
        [offset-.045,-.49,start-.12],[offset-.045,.09,start-.22]];
      surface(rudder,"#8a785a"); surface(rudder.map(([x,y,z]) => [x+.09,y,z]),"#9d8665");
    }
    if (catamaran) {
      shell(-.61,.39); shell(.61,.39);
      box(-.69,.69,.13,.28,-1.65,1.18,hullColor);
    } else {
      shell(0,1);
    }

    function upperWidth(z) {
      return catamaran && z < 1.79 ? Math.max(profile(z)[1], .61 + profile(z)[1]*.38) : profile(z)[1];
    }
    for (let i = 0; i < positions.length-1; i += 1) {
      const z0 = positions[i], z1 = positions[i+1];
      const width0 = upperWidth(z0), width1 = upperWidth(z1);
      for (let plank = -4; plank < 4; plank += 1) {
        const x0 = plank/4, x1 = (plank+1)/4;
        const tint = teak[(plank+teak.length*2)%teak.length];
        surface([deck(x0*width0,z0),deck(x1*width0,z0),deck(x1*width1,z1),deck(x0*width1,z1)],tint);
      }
    }
    for (let plank = -6; plank <= 6; plank += 1) {
      line(positions.map(z => deck(plank*upperWidth(z)/6,z,.012)), plank === 0 ? "#805d42" : "#97714c", plank % 3 === 0 ? .65 : .45);
    }
    for (const z of [start+.32, -.58, .68, end-.68]) {
      for (const side of [-1, 1]) {
        const x = side * upperWidth(z) * .91;
        const y = deck(x,z)[1];
        box(x-.025,x+.025,y,y+.036,z-.047,z+.047,"#a59265");
      }
    }

    for (const side of [-1,1]) {
      const rail = positions.filter(z => z > start+.12 && z < end-.11);
      for (const [rise,stroke,width] of [[.18,"#cfa76c",1.18],[.1,"#ded3a6",.7]]) {
        line(rail.map(z => deck(side*upperWidth(z)*.95,z,rise)),stroke,width);
      }
      for (let i = 0; i < rail.length; i += 2) {
        const z = rail[i];
        line([deck(side*upperWidth(z)*.95,z),deck(side*upperWidth(z)*.95,z,.19)], "#9e8054", 1);
      }
      for (const z of [-1.10,-.71,-.31,.08]) {
        if (catamaran) continue;
        const onShell = (height, position, forward) => {
          const [,half,sheer] = profile(position);
          return [side*(half*(.985+height*.26)+forward),sheer-.214+height,position];
        };
        const disc = (radius, forward) => Array.from({length:14}, (_, index) => {
          const angle = index*2*Math.PI/14;
          return onShell(Math.sin(angle)*radius,z+Math.cos(angle)*radius,forward);
        });
        surface(disc(.067,.064),brass,.15);
        surface(disc(.046,.069),glass,.07);
        line([onShell(.025,z-.023,.075),onShell(.031,z+.016,.075)],"#7aa2a3",.75);
      }
    }

    const cabinAft = -1.34;
    const cabinFore = -.38;
    const cabinWidth = catamaran ? .53 : .42;
    const roof = expedition ? .95 : .85;
    const cabin = expedition ? "#406c63" : "#ddd6b6";
    box(-cabinWidth-.04,cabinWidth+.04,.47,.56,cabinAft-.03,cabinFore+.05,bronze);
    box(-cabinWidth,cabinWidth,.54,roof,cabinAft,cabinFore,cabin);
    box(-cabinWidth-.07,cabinWidth+.07,roof,roof+.05,cabinAft-.08,cabinFore+.075,"#92734b");
    box(-cabinWidth-.045,cabinWidth+.045,roof+.05,roof+.092,cabinAft-.065,cabinFore+.06,"#ddc492");
    for (const side of [-1,1]) {
      for (const z of [-1.22,-.93,-.64]) {
        const x = side*(cabinWidth+.009);
        surface([[x,.63,z],[x,.63,z+.21],[x,roof-.039,z+.21],[x,roof-.039,z]],bronze,.09);
        const inner = x+side*.003;
        surface([[inner,.651,z+.019],[inner,.651,z+.191],[inner,roof-.057,z+.191],[inner,roof-.057,z+.019]],glass,.11);
        line([[inner+side*.003,roof-.077,z+.04],[inner+side*.003,roof-.065,z+.15]],"#9cc1b5",.9);
      }
      box(side*.26-.145,side*.26+.145,.55,.629,-1.94,-1.52,"#b68d5c");
      line([[side*.26,.631,-1.93],[side*.26,.631,-1.53]],"#e1bc7f",.75);
    }
    box(-.13,.13,.58,.76,cabinFore+.015,cabinFore+.035,"#725841");
    line([[-.02,.655,cabinFore+.04],[.06,.655,cabinFore+.04]],brass,1);
    box(-.22,.22,.55,.615,.96,1.32,"#9e7750");
    box(-.19,.19,.615,.636,.99,1.29,"#e2bc84");
    line([[-.17,.638,1.13],[.17,.638,1.13]],"#8b694b",.72);

    const mastZ = .21;
    const mastTop = clipper ? 3.72 : cutter || expedition ? 3.56 : schooner ? 3.24 : 3.38;
    const rear = start+.24;
    const bow = end-.04;
    turning([0,.46,mastZ],[[0,.071],[.10,.071],[.12,.065]],bronze);
    turning([0,.54,mastZ],[[0,.048],[1.38,.034],[2.30,.028],[mastTop-.54,.019]],"#855f40");
    turning([0,mastTop-.076,mastZ],[[0,.036],[.085,.026],[.108,0]],brass);

    const clothStyle = look.sailStyle || "classic";
    const gaff = clothStyle === "gaff";
    function sail(bottom, top, lower, upper, billow, jib = false) {
      const cloth = (t,u) => [
        Math.sin(u*Math.PI)*billow*(.70+Math.sin(t*Math.PI)*.30)+.021*u,
        mix(bottom[0],top[0],t) + .06*Math.sin(u*Math.PI)*(1-t),
        mix(bottom[1],top[1],t)+mix(lower,upper,t)*u,
      ];
      const rows = 9, cols = 6;
      for (let row = 0; row < rows; row += 1) {
        for (let col = 0; col < cols; col += 1) {
          const t = row/rows, next = (row+1)/rows, u = col/cols, upper = (col+1)/cols;
          let tint = sailTone;
          if (clothStyle === "panel" && row < 2) tint = blend(sailTone, jib ? "#ba9c68" : "#386663", .55);
          if (clothStyle === "seam" && col === 1) tint = blend(sailTone, "#f9f4d5", .43);
          if (clothStyle === "reef" && row < 3 && row % 2 === 0) tint = blend(sailTone, "#314f61", .40);
          if (clothStyle === "wing" && col < 2) tint = blend(sailTone,"#12365b",.33);
          surface([cloth(t,u),cloth(t,upper),cloth(next,upper),cloth(next,u)],tint,.08+Math.cos(u*Math.PI)*.05);
        }
      }
      for (const t of [0,.3,.61,.83,1]) {
        line(Array.from({length:9}, (_, i) => cloth(t,i/8)),t === 0 || t === 1 ? "#b7a382" : "#b9ad95",t === 0 ? 1.13 : .62);
      }
      for (const u of [0,1]) {
        line(Array.from({length:12}, (_, i) => cloth(i/11,u)),"#bbab88",.90);
      }
    }
    const mainsail = [1.10,mastZ+.028];
    const raised = clothStyle === "reef" ? .25 : 0;
    const hasForemast = schooner || clothStyle === "twin";
    const foremast = 1.12;
    const foremastTop = schooner ? 2.85 : 2.48;
    sail([mainsail[0]+raised,mainsail[1]],[mastTop-.18,mastZ-.05],
      rear-mastZ+(clothStyle === "triangle" ? .60 : .27),gaff ? -.77 : -.035,clothStyle === "wing" ? .51 : .31);
    if (hasForemast) {
      sail([.91,bow-.25],[foremastTop-.16,foremast+.09],-(bow-foremast-.45),-.028,.19,true);
      turning([0,.48,foremast],[[0,.043],[1.16,.032],[foremastTop-.48,.021]],"#8d6743");
      sail([1.02,foremast],[foremastTop-.12,foremast-.03],-.74,-.055,.18);
      line([[0,1.00,foremast],[0,1.00,foremast-.79]],"#a58962",1.35);
    } else {
      sail([.91,bow-.25],[mastTop-.52,mastZ+.18],-(bow-mastZ-(clothStyle === "jib" ? .24 : .53)), -.017,.24,true);
    }
    line([[0,1.07,mastZ],[0,1.13,rear+.24]],"#957252",1.9);
    if (gaff) line([[0,mastTop-.2,mastZ],[0,mastTop-.15,mastZ-.83]],"#99744d",1.8);
    line([[0,.78,bow-.29],[0,1.0,bow+.47]],"#b28753",2.3);
    for (const anchor of [[0,.85,bow+.43],[0,.63,rear],[.75,.62,-.67],[-.75,.62,-.67]]) {
      line([[0,mastTop-.06,mastZ],anchor],"#a29478",.7);
    }
    for (const side of [-1,1]) {
      line([[side*.68,.56,.92],[side*.58,.67,.68],[0,1.12,mastZ]],"#c6ae83",.76);
    }
    const flagStyle = look.flagStyle || "pennant";
    const longBanner = ["ribbon", "pennant-long"].includes(flagStyle);
    const pennant = (t,bottom) => [.12*Math.sin(Math.PI*t*1.2),mastTop+.04-Math.sin(t*5)*.039-bottom,
      mastZ-t*(longBanner ? .79 : .58)];
    const bottom = flagStyle === "swallowtail" ? [.22,.21,.16,.22,.21] : flagStyle === "burgee" ?
      [.205,.177,.132,.085,.036] : ["ensign","square"].includes(flagStyle) ? [.22,.22,.22,.22,.22] :
        flagStyle === "ribbon" ? [.09,.09,.08,.078,.065] : flagStyle === "fork" ? [.18,.16,.17,.081,.15] :
          [.145,.11,.072,.047,.012];
    for (let i = 0; i < 4; i += 1) {
      const t = i/4, next = (i+1)/4;
      surface([pennant(t,0),pennant(next,0),pennant(next,bottom[i+1]),pennant(t,bottom[i])],banner,.07);
    }
    line([pennant(0,.09),pennant(.19,.09),pennant(.34,.074)],"#ebdfae",1.2);
    if (flagStyle === "ensign") {
      line([pennant(.16,.025),pennant(.18,.188)],"#eae3c8",2);
      line([pennant(.05,.108),pennant(.72,.108)],"#eae3c8",2);
    }

    if (look.lamp) {
      const lamp = color(look.lamp,"#edc67c");
      const lampStyle = look.lampStyle || "lantern";
      const z = bow-.38;
      const raisedLight = lampStyle === "signal" ? .155 : 0;
      for (const x of lampStyle === "twin" ? [-.16,.16] : [0]) {
        const y = deck(x,z)[1]+.04+raisedLight;
        turning([x,y-.12,z],[[0,.066],[.085,.047],[.12,.071]],bronze);
        if (lampStyle === "globe") {
          turning([x,y,z],[[0,.044],[.037,.082],[.107,.086],[.16,.053],[.169,.022]],lamp,10);
        } else if (lampStyle === "signal") {
          turning([x,y,z],[[0,.04],[.04,.071],[.12,.10],[.17,.044],[.19,.015]], [bronze,lamp,lamp,bronze],8);
          line([[x,.58,z],[x,y-.1,z]],bronze,1.7);
        } else {
          turning([x,y,z],[[0,.067],[.025,.070],[lampStyle === "beacon" ? .19 : .145,.065],[.21,.075],[.25,.027]],
            [brass,lamp,lamp,bronze],lampStyle === "beacon" ? 10 : 6);
          for (const side of lampStyle === "cage" ? [-1,1] : [1]) {
            line([[x+side*.05,y+.02,z-.035],[x+side*.052,y+.153,z-.035]],bronze,.83);
          }
        }
      }
    }
    return { renderables, vertices, start, end, projectedX: new Float32Array(vertices.length),
      projectedY: new Float32Array(vertices.length) };
  }

  function mount(canvas, {onHeading = () => {}, onView = () => {}} = {}) {
    const context = canvas.getContext("2d");
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    let parts = yacht({});
    let yaw = startYaw, pitch = startPitch, frame = 0, anchor = null;
    let sailing = false, visible = true, startedAt = 0;
    let fit = null;

    function frameGeometry(width,height,ca,sa,cp,sp) {
      if (fit?.width === width && fit?.height === height) return fit;
      let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
      for (const [x,y,z] of parts.vertices) {
        const altitude = y-1.58;
        const forward = z*ca-x*sa;
        const lens = 18/(18-(altitude*sp+forward*cp));
        const horizontal = (x*ca+z*sa)*lens;
        const vertical = (forward*sp-altitude*cp)*lens;
        minX = Math.min(minX,horizontal);
        maxX = Math.max(maxX,horizontal);
        minY = Math.min(minY,vertical);
        maxY = Math.max(maxY,vertical);
      }
      const scale = Math.min(width/6.9,height/4.92,width*.89/(maxX-minX),height*.87/(maxY-minY));
      fit = {width,height,scale,centerX:width*.50-(minX+maxX)*scale*.5,centerY:height*.51-(minY+maxY)*scale*.5};
      return fit;
    }

    function draw(now) {
      frame = 0;
      const width = canvas.clientWidth, height = canvas.clientHeight;
      if (!visible || !context || width === 0 || height === 0) return;
      const dpr = Math.min(devicePixelRatio || 1, 1.5);
      const bitmapWidth = Math.round(width*dpr), bitmapHeight = Math.round(height*dpr);
      if (canvas.width !== bitmapWidth || canvas.height !== bitmapHeight) {
        canvas.width = bitmapWidth;
        canvas.height = bitmapHeight;
      }
      context.setTransform(dpr,0,0,dpr,0,0);
      context.clearRect(0,0,width,height);

      const animated = sailing && !reducedMotion.matches;
      const time = animated ? (now-startedAt)/1000 : 0;
      const bob = animated ? Math.sin(time*2.4)*.045 : 0;
      const roll = animated ? Math.sin(time*1.9)*.046 : 0;
      const ca = Math.cos(yaw), sa = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
      const {scale,centerX,centerY} = frameGeometry(width,height,ca,sa,cp,sp);
      const cr = Math.cos(roll), sr = Math.sin(roll);
      function projectWater(x,y,z) {
        const forward = z*ca-x*sa;
        const depth = (y-1.58)*sp+forward*cp;
        const lens = 18/(18-depth);
        return [centerX+(x*ca+z*sa)*scale*lens,centerY-((y-1.58)*cp-forward*sp)*scale*lens];
      }

      const [shadowX,shadowY] = projectWater(0,-.20,0);
      context.save();
      context.translate(shadowX,shadowY);
      context.scale(1,.25);
      const shadow = context.createRadialGradient(0,0,0,0,0,scale*2.22);
      shadow.addColorStop(0,"#174e5590");
      shadow.addColorStop(1,"#174e5500");
      context.fillStyle = shadow;
      context.fillRect(-scale*2.3,-scale*2.3,scale*4.6,scale*4.6);
      context.restore();
      if (animated) {
        for (const side of [-1,1]) {
          for (let i = 0; i < 9; i += 1) {
            const wave = (i + time*2.2%1)/9;
            const stern = parts.start-wave*2.5;
            const spread = .16+wave*1.12;
            const [x,y] = projectWater(side*spread,-.19,stern);
            const [u,v] = projectWater(side*(spread+.32),-.19,stern-.18);
            context.beginPath();
            context.moveTo(x,y);
            context.quadraticCurveTo(mix(x,u,.45),mix(y,v,.5)+scale*.025,u,v);
            context.lineWidth = 1.8-wave;
            context.strokeStyle = "rgba(236,254,249,"+(.83-wave*.75)+")";
            context.stroke();
          }
          for (let i = 0; i < 4; i += 1) {
            const wave = (i + time*3.1%1)/4;
            const bow = parts.end-.35-wave*1.1;
            const spread = .13+wave*.52;
            const [x,y] = projectWater(side*spread,-.13,bow);
            const [u,v] = projectWater(side*(spread+.25),-.15,bow-.17);
            context.beginPath();
            context.moveTo(x,y);
            context.quadraticCurveTo(mix(x,u,.45),mix(y,v,.5)-scale*.026,u,v);
            context.lineWidth = 1.65-wave*.65;
            context.strokeStyle = "rgba(243,255,249,"+(.68-wave*.58)+")";
            context.stroke();
          }
        }
      }
      const { vertices, projectedX, projectedY, renderables } = parts;
      const depthX = sr*sp-cr*sa*cp, depthY = cr*sp+sr*sa*cp, depthZ = ca*cp;
      const depthOffset = (bob-1.58)*sp;
      for (let index = 0; index < vertices.length; index += 1) {
        const [x,y,z] = vertices[index];
        const leanX = x*cr-y*sr;
        const leanY = x*sr+y*cr+bob-1.58;
        const forward = z*ca-leanX*sa;
        const lensScale = 18*scale/(18-(x*depthX+y*depthY+z*depthZ+depthOffset));
        projectedX[index] = centerX+(leanX*ca+z*sa)*lensScale;
        projectedY[index] = centerY-(leanY*cp-forward*sp)*lensScale;
      }
      for (const part of renderables) {
        const [x,y,z] = part.center;
        part.depth = x*depthX+y*depthY+z*depthZ;
      }
      renderables.sort((left,right) => left.depth-right.depth || left.order-right.order);
      context.lineJoin = "round";
      context.lineCap = "round";
      for (const part of renderables) {
        const { indices } = part;
        context.beginPath();
        context.moveTo(projectedX[indices[0]],projectedY[indices[0]]);
        for (let i = 1; i < indices.length; i += 1) {
          const vertex = indices[i];
          context.lineTo(projectedX[vertex],projectedY[vertex]);
        }
        if (part.fill) {
          context.closePath();
          context.fillStyle = context.strokeStyle = part.fill;
          context.lineWidth = .54;
          context.fill();
        } else {
          context.strokeStyle = part.stroke;
          context.lineWidth = part.width;
        }
        context.stroke();
      }
      if (animated) update();
    }
    function update() {
      if (!frame) frame = requestAnimationFrame(draw);
    }
    function updateView(name = "") {
      fit = null;
      const x = Math.sin(yaw);
      const y = Math.sin(pitch)*Math.cos(yaw);
      const length = Math.hypot(x,y);
      onHeading({x:length > .015 ? x/length : 0, y:length > .015 ? y/length : 0,
        depth:Math.cos(pitch)*Math.cos(yaw)});
      onView(name);
      update();
    }
    canvas.addEventListener("pointerdown", event => {
      if (!event.isPrimary || event.button !== 0) return;
      canvas.focus({preventScroll:true});
      canvas.setPointerCapture(event.pointerId);
      anchor = {id:event.pointerId,x:event.clientX,y:event.clientY};
    });
    canvas.addEventListener("pointermove", event => {
      if (event.pointerId !== anchor?.id) return;
      yaw += (event.clientX-anchor.x)*.012;
      pitch = clamp(pitch+(anchor.y-event.clientY)*.008,-quarterTurn,quarterTurn);
      anchor = {id:event.pointerId,x:event.clientX,y:event.clientY};
      updateView();
    });
    canvas.addEventListener("lostpointercapture", () => {anchor = null;});
    canvas.addEventListener("keydown", event => {
      const keys = {ArrowLeft:[-.17,0],ArrowRight:[.17,0],ArrowUp:[0,.085],ArrowDown:[0,-.085]};
      if (!Object.hasOwn(keys,event.key)) return;
      event.preventDefault();
      yaw += keys[event.key][0];
      pitch = clamp(pitch+keys[event.key][1],-quarterTurn,quarterTurn);
      updateView();
    });
    new ResizeObserver(update).observe(canvas);
    reducedMotion.addEventListener("change",update);
    updateView();
    return {
      show(look) { parts = yacht(look); fit = null; update(); },
      reset() { yaw = startYaw; pitch = startPitch; updateView(); },
      setView(name) {
        if (!Object.hasOwn(views,name)) return;
        [yaw,pitch] = views[name];
        updateView(name);
      },
      setSailing(active) {
        sailing = Boolean(active);
        startedAt = performance.now();
        update();
      },
      setVisible(active) { visible = Boolean(active); update(); },
    };
  }

  window.ArkYacht = { mount };
})();
