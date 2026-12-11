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
  const flagShapes = {
    pennant:      { length: .66, hoist: .20, fly: .018, notch: 0, trim: "hem" },
    swallowtail:  { length: .74, hoist: .25, fly: .22, notch: .25, trim: "band" },
    burgee:       { length: .65, hoist: .24, fly: .035, notch: 0, trim: "band" },
    ensign:       { length: .70, hoist: .27, fly: .24, notch: 0, trim: "cross" },
    ribbon:       { length: .93, hoist: .13, fly: .082, notch: .065, trim: "hem" },
    square:       { length: .59, hoist: .29, fly: .26, notch: 0, trim: "frame" },
    fork:         { length: .80, hoist: .26, fly: .18, notch: .30, trim: "band" },
    "pennant-long": { length: .86, hoist: .22, fly: .026, notch: 0, trim: "hem" },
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
      const flexes = points.some(point => point.flutter);
      renderables.push({ indices, center, flexes, depth: 0, order: renderables.length, ...appearance });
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
    function spar(start, end, rootRadius, tipRadius, tint, sides = 6) {
      const delta = end.map((value, axis) => value-start[axis]);
      const length = Math.hypot(...delta);
      if (length < .001) return;
      const [x,y,z] = delta.map(value => value/length);
      const across = Math.hypot(x,z);
      const u = across > .001 ? [z/across,0,-x/across] : [1,0,0];
      const v = [y*u[2], z*u[0]-x*u[2], -y*u[0]];
      const ring = (center, radius) => Array.from({length:sides}, (_, side) => {
        const angle = side*2*Math.PI/sides;
        return center.map((axis, index) => axis+radius*(u[index]*Math.cos(angle)+v[index]*Math.sin(angle)));
      });
      const root = ring(start,rootRadius), tip = ring(end,tipRadius);
      for (let i = 0; i < sides; i += 1) {
        const next = (i+1)%sides;
        surface([root[i],root[next],tip[next],tip[i]],tint);
      }
      surface(tip,tint,-.08);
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
        Math.sin(u*Math.PI)*billow*(.66+Math.sin(t*Math.PI)*.34)+.035*u*(1-t),
        mix(bottom[0],top[0],t)+.066*Math.sin(u*Math.PI)*(1-t),
        mix(bottom[1],top[1],t)+mix(lower,upper,t)*u,
      ];
      const rows = 10, cols = 7;
      const shade = blend(sailTone, "#464b41", .27);
      for (let row = 0; row < rows; row += 1) {
        for (let col = 0; col < cols; col += 1) {
          const t = row/rows, next = (row+1)/rows, u = col/cols, upper = (col+1)/cols;
          let tint = sailTone;
          if (clothStyle === "panel" && row < 2) tint = blend(sailTone, jib ? "#ba9c68" : "#386663", .55);
          if (clothStyle === "seam" && col === 1) tint = blend(sailTone, "#f9f4d5", .43);
          if (clothStyle === "reef" && row < 3 && row % 2 === 0) tint = blend(sailTone, "#314f61", .40);
          if (clothStyle === "wing" && col < 2) tint = blend(sailTone,"#36586e",.32);
          surface([cloth(t,u),cloth(t,upper),cloth(next,upper),cloth(next,u)],tint,.08+Math.cos(u*Math.PI)*.05);
        }
      }
      for (const t of [0,.3,.61,.83,1]) {
        line(Array.from({length:9}, (_, i) => cloth(t,i/8)),shade,t === 0 ? 1.06 : .57);
      }
      for (const u of [0,1]) {
        line(Array.from({length:12}, (_, i) => cloth(i/11,u)),shade,.83);
      }
      return cloth;
    }
    const mainsail = [1.10,mastZ+.028];
    const raised = clothStyle === "reef" ? .25 : 0;
    const hasForemast = schooner || clothStyle === "twin";
    const foremast = 1.12;
    const foremastTop = schooner ? 2.85 : 2.48;
    const mainCloth = sail([mainsail[0]+raised,mainsail[1]],[mastTop-.18,mastZ-.05],
      rear-mastZ+(clothStyle === "triangle" ? .60 : .27),gaff ? -.77 : -.035,clothStyle === "wing" ? .51 : .31);
    if (hasForemast) {
      sail([.91,bow-.25],[foremastTop-.16,foremast+.09],-(bow-foremast-.45),-.028,.19,true);
      turning([0,.48,foremast],[[0,.043],[1.16,.032],[foremastTop-.48,.021]],"#8d6743");
      const foreCloth = sail([1.02,foremast],[foremastTop-.12,foremast-.03],-.74,-.055,.18);
      const [x,y,z] = foreCloth(0,1);
      spar([0,1.00,foremast],[x,y-.022,z-.046],.025,.013,"#a58962");
      line([[x,y,z],[x,y-.027,z-.041]],"#b89d6f",.83);
    } else {
      sail([.91,bow-.25],[mastTop-.52,mastZ+.18],-(bow-mastZ-(clothStyle === "jib" ? .24 : .53)), -.017,.24,true);
    }
    const [clewX,clewY,clewZ] = mainCloth(0,1);
    spar([0,clewY-.035,mastZ],[clewX,clewY-.035,clewZ-.067],.034,.016,"#957252");
    line([[clewX,clewY,clewZ],[clewX,clewY-.045,clewZ-.06]],"#b89d6f",.86);
    if (gaff) {
      const [x,y,z] = mainCloth(1,1);
      spar([0,mastTop-.16,mastZ],[x,y+.037,z-.043],.027,.014,"#99744d");
      line([[x,y,z],[x,y+.039,z-.039]],"#b89d6f",.86);
    }
    spar([0,.78,bow-.29],[0,1.0,bow+.47],.038,.018,"#b28753");
    for (const anchor of [[0,.85,bow+.43],[0,.63,rear],[.75,.62,-.67],[-.75,.62,-.67]]) {
      line([[0,mastTop-.06,mastZ],anchor],"#a29478",.7);
    }
    for (const side of [-1,1]) {
      line([[side*.68,.56,.92],[side*.58,.67,.68],[0,1.12,mastZ]],"#c6ae83",.76);
    }
    const flag = Object.hasOwn(flagShapes, look.flagStyle) ? flagShapes[look.flagStyle] : flagShapes.pennant;
    const flagTop = mastTop-.025;
    const flagHoistZ = mastZ-.023;
    const flagHem = blend(banner, "#403932", .28);
    const flagTrim = blend(banner, flag.trim === "cross" ? "#3d7068" : "#f1e1bc", .53);
    const flagColumns = 12;
    const flagRows = 7;
    const flagEdges = [0,.06,.26,.44,.56,.74,.94,1];
    function flagPoint(column, row, side) {
      const t = column/flagColumns;
      const v = flagEdges[row];
      const flyHeight = mix(flag.hoist, flag.fly, t);
      const cleft = flag.notch*(1-Math.abs(2*v-1));
      const bend = Math.sin(t*8.5-v*.75)*.095*Math.sin(t*Math.PI*.72);
      const point = [bend+side*.007,
        flagTop-(flag.hoist-flyHeight)*.34-v*flyHeight-.04*t*t+.034*Math.sin(t*6.7)*t,
        flagHoistZ-flag.length*t+cleft*t*t];
      // The hoist is fixed. Only the cloth away from the mast flexes under way.
      point.flutter = [t*6.9-v*.7, t**1.4];
      return point;
    }
    const flagLayers = [-1,1].map(side => Array.from({length:flagColumns+1}, (_, column) =>
      Array.from({length:flagRows+1}, (_, row) => flagPoint(column, row, side))));
    for (let column = 0; column < flagColumns; column += 1) {
      for (let row = 0; row < flagRows; row += 1) {
        let tint = banner;
        if (column === 0 || row === 0 || row === flagRows-1) tint = flagHem;
        else if ((flag.trim === "band" && row === 3) ||
                 (flag.trim === "cross" && (row === 3 || column === 3)) ||
                 (flag.trim === "frame" && (row === 1 || row === 5 || column === 10))) tint = flagTrim;
        for (const [side, layer] of flagLayers.entries()) {
          const foldShade = Math.cos((column+.5)*8.5/flagColumns-.32)*.11;
          const faceTint = side === 0 ? blend(tint, "#534939", .09) : tint;
          surface([layer[column][row], layer[column+1][row],
            layer[column+1][row+1], layer[column][row+1]], faceTint, foldShade);
        }
      }
      for (const row of [0, flagRows]) {
        surface([flagLayers[0][column][row], flagLayers[0][column+1][row],
          flagLayers[1][column+1][row], flagLayers[1][column][row]], flagHem);
      }
    }
    for (const column of [0, flagColumns]) {
      for (let row = 0; row < flagRows; row += 1) {
        surface([flagLayers[0][column][row], flagLayers[0][column][row+1],
          flagLayers[1][column][row+1], flagLayers[1][column][row]], flagHem);
      }
    }
    for (const height of [flagTop-.009, flagTop-flag.hoist+.012]) {
      turning([0,height,mastZ],[[0,.027],[.008,.031],[.017,.027]],brass,9);
    }
    line([[0,flagTop,mastZ-.03],[0,flagTop-flag.hoist,mastZ-.03]],"#bfa681",.75);

    if (look.lamp) {
      const lens = color(look.lamp,"#edc67c");
      const shade = blend(lens,"#514b38",.27);
      const glint = blend(lens,"#fff5d6",.36);
      const hardware = blend(bronze,"#273c39",.39);
      const lampStyle = look.lampStyle || "lantern";
      const signal = lampStyle === "signal";
      const twin = lampStyle === "twin";
      const beacon = lampStyle === "beacon";
      const z = bow-(twin ? .56 : .44);
      const count = lampStyle === "cage" || beacon ? 8 : 6;
      for (const x of twin ? [-.135,.135] : [0]) {
        // The foot follows the deck at this mounting point, including on the high bow.
        const base = deck(x,z)[1];
        const stem = signal ? .17 : .061;
        turning([x,base-.011,z],[[0,.084],[.019,.084],[.031,.061],[stem,.036],[stem+.014,.075]],
          [hardware,brass,hardware,brass],10);
        const y = base+stem+.014;
        if (lampStyle === "globe") {
          turning([x,y,z],[[0,.046],[.025,.069],[.059,.087],[.112,.086],[.146,.064],[.163,.041]],
            [shade,lens,lens,glint,lens],14);
          turning([x,y+.155,z],[[0,.048],[.013,.051],[.025,.038],[.034,.015],[.042,0]],
            [hardware,brass,hardware,brass],10);
        } else {
          const radius = signal ? .084 : twin ? .049 : .068;
          const height = beacon ? .16 : signal ? .109 : twin ? .088 : .122;
          turning([x,y,z],[[0,radius+.011],[.016,radius+.011],[.023,radius*.78]],[hardware,brass],count*2);
          turning([x,y+.016,z],[[0,radius*.72],[height*.22,radius*.78],[height*.74,radius*.78],[height,radius*.7]],
            [shade,lens,glint],count*2);
          turning([x,y+height+.01,z],[[0,radius+.012],[.014,radius+.012],[.027,radius*.91],
            [.057,radius*.31],[.069,.013],[.075,0]],[brass,hardware,hardware,brass,hardware],count*2);
          for (let index = 0; index < count; index += 1) {
            const angle = index*2*Math.PI/count;
            const dx = Math.cos(angle)*radius, dz = Math.sin(angle)*radius;
            spar([x+dx,y+.012,z+dz],[x+dx*.95,y+height+.018,z+dz*.95],.009,.008,hardware,4);
          }
        }
      }
    }
    return { renderables, vertices, start, end, projectedX: new Float32Array(vertices.length),
      projectedY: new Float32Array(vertices.length), projectedDepth: new Float32Array(vertices.length) };
  }

  function mount(canvas, {onHeading = () => {}, onView = () => {}} = {}) {
    const context = canvas.getContext("2d");
    const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
    let parts = yacht({});
    let look = {}, model = null, requestedModel = false;
    // Accessories with distinct geometry keep the original renderer until equivalent
    // meshes exist; purchases and previews must not silently show the wrong shape.
    const supportsModel = () => !["hull", "lamp", "flag", "sails"].some(slot => look[slot]);
    function prepareModel() {
      if (!visible || requestedModel || !supportsModel()) return;
      requestedModel = true;
      import("./ark-model/renderer.js").then(module => module.createRenderer()).then(renderer => {
        model = renderer;
        update();
      }).catch(() => { /* The existing renderer remains usable on any load/WebGL failure. */ });
    }
    let yaw = startYaw, pitch = startPitch, frame = 0, anchor = null;
    let sailing = false, visible = true, startedAt = 0;
    let fit = null;

    function frameGeometry(width,height,ca,sa,cp,sp) {
      if (fit?.width === width && fit?.height === height) return fit;
      let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
      for (const vertex of parts.vertices) {
        if (vertex.flutter) continue;
        const [x,y,z] = vertex;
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
      if (model && supportsModel()) {
        try {
          if (model.render(look, {width,height,dpr,scale,centerX,centerY,ca,sa,cp,sp,bob,roll}, context)) {
            canvas.dataset.renderer = "model";
            if (animated) update();
            return;
          }
        } catch {
          model = null;
        }
      }
      canvas.dataset.renderer = "canvas";
      const { vertices, projectedX, projectedY, projectedDepth, renderables } = parts;
      const depthX = sr*sp-cr*sa*cp, depthY = cr*sp+sr*sa*cp, depthZ = ca*cp;
      const depthOffset = (bob-1.58)*sp;
      for (let index = 0; index < vertices.length; index += 1) {
        const vertex = vertices[index];
        let [x,y,z] = vertex;
        if (animated && vertex.flutter) {
          const [phase, flex] = vertex.flutter;
          const gust = time*6.2-phase;
          x += Math.sin(gust)*flex*.057;
          y += Math.sin(gust+.65)*flex*.028;
        }
        const leanX = x*cr-y*sr;
        const leanY = x*sr+y*cr+bob-1.58;
        const forward = z*ca-leanX*sa;
        const depth = x*depthX+y*depthY+z*depthZ;
        if (vertex.flutter) projectedDepth[index] = depth;
        const lensScale = 18*scale/(18-depth-depthOffset);
        projectedX[index] = centerX+(leanX*ca+z*sa)*lensScale;
        projectedY[index] = centerY-(leanY*cp-forward*sp)*lensScale;
      }
      for (const part of renderables) {
        const [x,y,z] = part.center;
        if (animated && part.flexes) {
          let depth = 0;
          for (const index of part.indices) depth += projectedDepth[index];
          part.depth = depth/part.indices.length;
        } else {
          part.depth = x*depthX+y*depthY+z*depthZ;
        }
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
      show(nextLook) { look = nextLook; parts = yacht(look); fit = null; prepareModel(); update(); },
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
      setVisible(active) { visible = Boolean(active); prepareModel(); update(); },
    };
  }

  window.ArkYacht = { mount };
})();
