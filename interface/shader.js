(() => {
  const canvas = document.getElementById("shader");
  const gl = canvas.getContext("webgl", {alpha:false, antialias:false});
  if (!gl) return;
  const program = gl.createProgram();
  function attach(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader,source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) return false;
    gl.attachShader(program,shader);
    gl.deleteShader(shader);
    return true;
  }

  const vertex = "attribute vec2 pos; void main(){ gl_Position=vec4(pos,0.,1.); }";
  const fragment = `
    precision mediump float;
    uniform vec2 size;
    uniform float time;
    uniform vec3 tint;
    uniform float mode;
    void main(){
      vec2 uv=gl_FragCoord.xy/size;
      vec2 p=(uv-vec2(.68,.49))*vec2(size.x/size.y,1.);
      vec2 q=mat2(.866,-.5,.5,.866)*p;
      q.y*=1.47;
      float r=length(q);
      float a=atan(q.y,q.x+0.00001);
      float surface=r+.023*sin(a*3.+time*.19)+.016*cos(a*7.-r*9.);
      if(mode>.5 && mode<1.5){
        vec2 box=abs(q);
        float m=max(box.x,box.y);
        surface=m+.18*min(box.x,box.y)+.023*sin(a*4.-time*.17);
      }else if(mode>1.5){
        surface=r+.11*cos(a*2.+.3)+.04*sin(a*5.-r*3.+time*.16);
      }
      float band=abs(fract(surface*31.)-.5);
      float lines=(1.-smoothstep(.02,.105,band))*smoothstep(.05,.19,r)*(1.-smoothstep(.62,.82,r));
      float sweep=.22+.78*pow(.5+.5*cos(a-1.1),1.6);
      float glow=exp(-3.3*r*r);
      float grit=fract(sin(dot(mod(gl_FragCoord.xy,71.),vec2(13.41,37.97)))*431.7);
      vec3 color=vec3(.052)+tint*(.15+.44*glow);
      color+=lines*sweep*tint*.73;
      color+=.013*(grit-.5);
      gl_FragColor=vec4(color,1.);
    }`;
  if (!attach(gl.VERTEX_SHADER,vertex) || !attach(gl.FRAGMENT_SHADER,fragment)) return;
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) return;
  gl.useProgram(program);
  canvas.classList.add("ready");
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW);
  const pos=gl.getAttribLocation(program,"pos");
  gl.enableVertexAttribArray(pos);
  gl.vertexAttribPointer(pos,2,gl.FLOAT,false,0,0);
  const size=gl.getUniformLocation(program,"size"), time=gl.getUniformLocation(program,"time");
  const tint=gl.getUniformLocation(program,"tint");
  const mode=gl.getUniformLocation(program,"mode");
  const scenes={
    pncp:{mode:0,tint:[.28,.37,.17]},
    cve:{mode:1,tint:[.34,.27,.49]},
    seo:{mode:2,tint:[.45,.28,.13]},
  };
  const motion=matchMedia("(prefers-reduced-motion: reduce)");
  let visible=true, frame=0, last=0;

  function draw(now=0) {
    const scale=Math.min(devicePixelRatio,1.5);
    const w=Math.max(1,Math.round(canvas.clientWidth*scale));
    const h=Math.max(1,Math.round(canvas.clientHeight*scale));
    if (canvas.width!==w || canvas.height!==h) {
      canvas.width=w;
      canvas.height=h;
    }
    gl.viewport(0,0,w,h);
    gl.uniform2f(size,w,h);
    gl.uniform1f(time,motion.matches?0:now/1000);
    const scene=scenes[document.documentElement.dataset.project] ?? scenes.pncp;
    gl.uniform3fv(tint,scene.tint);
    gl.uniform1f(mode,scene.mode);
    gl.drawArrays(gl.TRIANGLES,0,3);
  }
  function tick(now) {
    if (now-last>40) {
      last=now;
      draw(now);
    }
    frame=requestAnimationFrame(tick);
  }
  function sync() {
    cancelAnimationFrame(frame);
    draw(performance.now());
    if (!motion.matches && !document.hidden && visible) frame=requestAnimationFrame(tick);
  }
  new ResizeObserver(()=>draw(performance.now())).observe(canvas);
  new IntersectionObserver(([entry])=>{
    visible=entry.isIntersecting;
    sync();
  }).observe(canvas);
  document.addEventListener("visibilitychange",sync);
  window.addEventListener("hashchange",sync);
  motion.addEventListener("change",sync);
  sync();
})();
