(() => {
  const wrap = (value, limit) => ((value % limit) + limit) % limit;
  const noise = index => wrap(Math.sin(index*73.725)*13758.55,1);

  function mount(canvas) {
    const ctx = canvas.getContext("2d");
    const backdrop = document.createElement("canvas");
    const baseContext = backdrop.getContext("2d");
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const bands = Array.from({length:76}, (_, index) => ({
      distance:noise(index+179), origin:noise(index+27)*1.27, length:noise(index+39),
      fold:noise(index+67), x:0, y:0, span:0, lift:0, group:0,
    }));
    const layers = Array.from({length:6}, (_, index) => ({
      shadow:"rgba(28,86,85,"+(.060+index*.023)+")",
      edge:"rgba(240,252,235,"+(.18+index*.046)+")",
      shadowWidth:.53+index*.42, edgeWidth:.50+index*.16,
    }));
    let playing = false, visible = true, frame = 0, previousTime = 0, lastPaint = 0;
    let width = 0, height = 0, horizon = 0, ratio = 1;
    let oceanX = 0, oceanY = 0;
    let heading = {x:-1,y:0,depth:0};

    function drawBackdrop() {
      if (!baseContext || !width || !height) return;
      const sky = baseContext.createLinearGradient(0,0,0,horizon+8);
      sky.addColorStop(0,"#d0e8df");
      sky.addColorStop(1,"#eef5e8");
      baseContext.fillStyle = sky;
      baseContext.fillRect(0,0,width,horizon+2);
      const light = baseContext.createRadialGradient(width*.65,horizon*.65,3,width*.65,horizon*.65,width*.48);
      light.addColorStop(0,"#fff7d9d5");
      light.addColorStop(1,"#fff7d900");
      baseContext.fillStyle = light;
      baseContext.fillRect(0,0,width,horizon);
      const water = baseContext.createLinearGradient(0,horizon,0,height);
      water.addColorStop(0,"#b2d2c7");
      water.addColorStop(.33,"#8bb9b2");
      water.addColorStop(.68,"#629993");
      water.addColorStop(1,"#356d70");
      baseContext.fillStyle = water;
      baseContext.fillRect(0,horizon,width,height-horizon);
      baseContext.fillStyle = "#edf6e6a0";
      baseContext.fillRect(0,horizon,width,1);
    }

    function draw() {
      if (!ctx || !visible || !width || !height) return;
      ctx.drawImage(backdrop,0,0,width,height);
      for (const band of bands) {
        const distance = wrap(band.distance-oceanY,1);
        const depth = distance*distance;
        band.x = (wrap(band.origin-oceanX*(.28+depth*.72),1.27)-.19)*width;
        band.y = horizon+depth*(height-horizon);
        band.span = (.013+depth*.119)*width*(.55+band.length);
        band.lift = (.37+depth*9.9)*(.45+band.fold);
        band.group = Math.min(layers.length-1,Math.floor(depth*layers.length));
      }
      for (let index=0; index<layers.length; index+=1) {
        const layer = layers[index];
        ctx.beginPath();
        for (const band of bands) {
          if (band.group !== index) continue;
          const {x,y,span,lift} = band;
          ctx.moveTo(x,y);
          ctx.bezierCurveTo(x+span*.34,y-lift,x+span*.73,y+lift*.54,x+span,y);
        }
        ctx.strokeStyle = layer.shadow;
        ctx.lineWidth = layer.shadowWidth;
        ctx.stroke();
        ctx.beginPath();
        for (const band of bands) {
          if (band.group !== index) continue;
          const {x,y,span,lift} = band;
          const crest = y-.65-index*.24;
          ctx.moveTo(x+span*.06,crest);
          ctx.bezierCurveTo(x+span*.39,crest-lift,x+span*.68,crest+lift*.42,x+span*.87,crest);
        }
        ctx.strokeStyle = layer.edge;
        ctx.lineWidth = layer.edgeWidth;
        ctx.stroke();
      }
    }

    function animate(now) {
      if (previousTime) {
        const step = Math.min((now-previousTime)/1000,.067);
        const endOn = Math.hypot(heading.x,heading.y)<.015;
        // At an end-on angle, the surface recedes/approaches through the vanishing point.
        const vertical = endOn ? -heading.depth : heading.y;
        oceanX += heading.x*step*.14;
        oceanY += vertical*step*.06;
      }
      previousTime = now;
      if (now-lastPaint >= 30) {
        draw();
        lastPaint = now;
      }
      frame = requestAnimationFrame(animate);
    }

    function refresh() {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      previousTime = 0;
      if (playing && visible && !motion.matches) frame = requestAnimationFrame(animate);
      else draw();
    }

    new ResizeObserver(([entry]) => {
      width = entry.contentRect.width;
      height = entry.contentRect.height;
      horizon = height*.26;
      ratio = Math.min(devicePixelRatio || 1,1.5);
      canvas.width = backdrop.width = Math.round(width*ratio);
      canvas.height = backdrop.height = Math.round(height*ratio);
      ctx?.setTransform(ratio,0,0,ratio,0,0);
      baseContext?.setTransform(ratio,0,0,ratio,0,0);
      drawBackdrop();
      draw();
    }).observe(canvas);
    motion.addEventListener("change",refresh);
    return {
      setHeading(vector) { heading = vector; },
      setSailing(value) {
        if (playing === Boolean(value)) return;
        playing = Boolean(value);
        if (!playing) oceanX = oceanY = 0;
        refresh();
      },
      setVisible(value) {
        if (visible === Boolean(value)) return;
        visible = Boolean(value);
        refresh();
      },
    };
  }
  window.ArkSea = { mount };
})();
