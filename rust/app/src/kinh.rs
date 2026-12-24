//! Kính lỏng thật (Liquid Glass) vẽ bằng GPU: chụp phần hình đã vẽ phía sau, làm mờ, bẻ cong ở mép như thấu kính dày,
//! nâng/hạ độ sáng cho chữ dễ đọc, viền phản quang theo hướng đèn, loé sáng từ chỗ bấm. Chỉ có ở bộ vẽ OpenGL;
//! máy chạy đường dự phòng (Direct3D / test không cửa sổ) thì `on()` = false và ui.rs dùng kính vẽ tay.
use eframe::{egui, egui_glow, glow::{self, HasContext, PixelUnpackData}};
use std::{cell::RefCell, sync::{atomic::{AtomicBool, Ordering::Relaxed}, Arc}};

static ON: AtomicBool = AtomicBool::new(false);
pub fn on() -> bool { ON.load(Relaxed) }

#[derive(Clone, Copy, PartialEq)]
pub enum Mode { /** kính mờ: thanh nổi, bảng, menu */ Glass, /** thấu kính trong: viên chọn lúc đang trượt */ Lens, /** dải mờ dần: 1 = từ mép trên, -1 = từ mép dưới, 0 = cả vùng */ Veil(f32) }
/// Độ dài tính theo điểm giao diện. `tint` = màu pha và tỉ lệ pha; `lum` = độ sáng thấp nhất (nền sáng) hoặc cao nhất (nền tối) của mặt kính; với Lens là độ mạnh 0..1.
#[derive(Clone, Copy)]
pub struct Glass { pub mode: Mode, pub r: egui::Rect, pub cr: f32, pub blur: f32, pub bend: f32, pub tint: [f32; 4], pub lum: f32, pub shade: f32, pub vis: f32, pub glow: [f32; 3], pub dark: bool, /** 0 = kính thường, 1 = kính "Clear" của iOS 27 */ pub clr: f32,
    /** 0 = khung bo góc, 1 = giọt bầu dục */ pub oval: f32, /** viên thứ hai (nút) dính vào khung như hai giọt nước nhập một */ pub b: Option<egui::Rect>, /** hai viên cách nhau dưới chừng này thì mọc cổ dính (điểm) */ pub goo: f32 }
impl Default for Glass { fn default() -> Self { Glass { mode: Mode::Glass, r: egui::Rect::NOTHING, cr: 1.0, blur: 0.0, bend: 0.0, tint: [0.0; 4], lum: 0.0, shade: 0.0, vis: 1.0, glow: [0.0; 3], dark: false, clr: 0.0, oval: 0.0, b: None, goo: 24.0 } } }

impl Glass {
    fn all(&self) -> egui::Rect { self.b.map_or(self.r, |b| self.r.union(b)) }
    pub fn shape(self) -> egui::Shape {
        egui::Shape::Callback(egui::PaintCallback { rect: self.all().expand(50.0), callback: Arc::new(egui_glow::CallbackFn::new(move |i, p| GPU.with_borrow_mut(|g| if let Some(g) = g { unsafe { g.paint(p.gl(), &i, &self) } }))) })
    }
}

const VS: &str = "#version 140
uniform vec4 quad;
void main(){ vec2 a=vec2(float(gl_VertexID&1),float(gl_VertexID>>1)); gl_Position=vec4(mix(quad.xy,quad.zw,a),0.,1.); }";
const BLUR: &str = "#version 140
uniform sampler2D t; uniform vec2 dir, sz, lim; uniform float sg; out vec4 o;
void main(){ vec3 s=vec3(0.); float w=0.;
 for(int i=-8;i<=8;i++){ float x=float(i)*sg*.32; float g=exp(-.5*x*x/(sg*sg)); s+=texture(t,clamp(gl_FragCoord.xy+dir*x,vec2(.5),lim-.5)/sz).rgb*g; w+=g; }
 o=vec4(s/w,1.); }";
const FS: &str = "#version 140
uniform sampler2D tb, ts; uniform vec4 src; uniform vec2 ub, us; uniform vec4 box, box2, tint; uniform vec3 glow;
uniform float cr, px, bend, lum, shade, vis, dark, way, oval, soft, goo, clr; uniform int mode; out vec4 o;
const vec3 Y=vec3(.299,.587,.114);
vec3 B(vec2 p){ return texture(tb,clamp(p-src.xy,vec2(3.),src.zw-3.)*ub).rgb; }
vec3 S(vec2 p){ return texture(ts,clamp(p-src.xy,vec2(.5),src.zw-.5)*us).rgb; }
vec3 C(vec2 p){ return soft>=1.?B(p):soft<=0.?S(p):mix(S(p),B(p),soft); }
float rb(vec2 p, vec2 h, float cr){ float mn=min(h.x,h.y), k=clamp((mn/cr-1.)*1.5,0.,1.), n=mix(2.,2.5,k), r=min(cr*mix(1.,1.2,k),mn);
 vec2 q=abs(p)-h+r, a=max(q,0.); return min(max(q.x,q.y),0.)+pow(pow(a.x,n)+pow(a.y,n),1./n)-r; }
float sd(vec2 p){ float d=rb(p,box.zw,cr);
 if(oval>0.){ float a=length(p/box.zw), b=length(p/(box.zw*box.zw)); d=mix(d,a>.01?a*(a-1.)/b:-min(box.z,box.w),oval); }
 if(box2.z>0.){ float e=rb(p-box2.xy,box2.zw,min(box2.z,box2.w)), k=max(goo,.01)*px, h=max(k-abs(d-e),0.)/k; d=min(d,e)-h*h*k*.25; }
 return d; }
float noise(){ return (fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5)/255.; }
void main(){
 vec2 f=gl_FragCoord.xy, p=f-box.xy;
 if(mode==2){ float h=way==0.?1.:clamp((p.y*way+box.w)/(2.*box.w),0.,1.); h=h*h*(3.-2.*h);
  o=vec4(mix(B(f),tint.rgb,tint.a)+noise(),1.)*h*vis; return; }
 float d=sd(p), cov=clamp(.5-d,0.,1.);
 float sh=shade*pow(1.-clamp(sd(p+vec2(0.,7.*px))/(34.*px),0.,1.),3.)+(dark>.5?.25:.10)*step(.001,shade)*(1.-smoothstep(0.,1.3*px,d));
 vec3 c=vec3(0.);
 if(cov>0.){
  vec2 n=vec2(sd(p+vec2(1.,0.))-sd(p-vec2(1.,0.)),sd(p+vec2(0.,1.))-sd(p-vec2(0.,1.))); n/=max(length(n),1e-4);
  float in_=max(-d,0.), u=1.-clamp(in_/min(min(box.z,box.w)*.95,bend*1.5),0.,1.), disp=bend*(1.-sqrt(max(1.-u*u,0.)));
  // ánh sáng đi qua mép cong bị bẻ vào trong; ba màu lệch nhau một chút như thuỷ tinh thật
  if(mode==0){ // kính càng trong thì càng làm mịn dọc theo mép, không thì chữ nhỏ bị kéo thành sọc mã vạch
   int N=clr*u>.01?2:0; float tn=mix(.10,.04,clr); for(int i=-N;i<=N;i++){ vec2 g=f-n*disp+vec2(-n.y,n.x)*float(i)*1.4*px*u*clr; c+=vec3(C(g+n*disp*tn).r,C(g).g,C(g-n*disp*tn).b); } c/=float(2*N+1); c=mix(vec3(dot(c,Y)),c,mix(1.6,1.06,clr));
   c=mix(c,tint.rgb,tint.a); float l=dot(c,Y); c=dark>.5?c*min(1.,lum/max(l,.001)):c+max(0.,lum-l); }
  else { vec2 g=box.xy+p/(1.+.09*lum)-n*disp; c=vec3(C(g+n*disp*.12).r,C(g).g,C(g-n*disp*.12).b); c=mix(c,tint.rgb,tint.a); }
  float a=dot(n,vec2(-.50,.866)), lob=pow(max(a,0.),2.)+.75*pow(max(-a,0.),2.5), w=(dark>.5?.55:.9)*(mode==1?lum:1.);
  c+=(1.-smoothstep(.6*px,.6*px+1.,in_))*(.16+.84*lob)*w+exp(-in_/(3.5*px))*lob*.16*w;
  if(glow.z>0.){ vec2 q=f-glow.xy; c+=glow.z*exp(-dot(q,q)/(1800.*px*px)); }
  c=clamp(c+noise(),0.,1.);
 }
 o=vec4(c*cov,cov+min(sh,.6)*(1.-cov))*vis; }";

struct Tex { t: glow::Texture, f: glow::Framebuffer, w: i32, h: i32 }
struct Gpu { vao: glow::VertexArray, blur: glow::Program, main: glow::Program, /** 0 nguyên cỡ, 1 nửa, 2 và 3 một phần tư */ tex: [Tex; 4] }
thread_local! { static GPU: RefCell<Option<Gpu>> = const { RefCell::new(None) }; }

/// Gọi một lần lúc mở app. Không dựng được (driver quá cũ) thì thôi, app vẫn chạy với kính vẽ tay.
pub fn init(gl: Option<&Arc<glow::Context>>) {
    let g = gl.and_then(|gl| unsafe { let v = gl.version(); if v.is_embedded || (v.major, v.minor) < (3, 1) { None } else { Gpu::new(gl).ok() } });
    ON.store(g.is_some(), Relaxed); GPU.set(g);
}

impl Gpu {
    unsafe fn new(gl: &glow::Context) -> Result<Gpu, String> {
        let prog = |fs: &str| -> Result<glow::Program, String> {
            let p = gl.create_program()?;
            for (k, s) in [(glow::VERTEX_SHADER, VS), (glow::FRAGMENT_SHADER, fs)] {
                let x = gl.create_shader(k)?; gl.shader_source(x, s); gl.compile_shader(x);
                if !gl.get_shader_compile_status(x) { return Err(gl.get_shader_info_log(x)); }
                gl.attach_shader(p, x); gl.delete_shader(x);
            }
            gl.link_program(p); if gl.get_program_link_status(p) { Ok(p) } else { Err(gl.get_program_info_log(p)) }
        };
        let tex = || -> Result<Tex, String> { Ok(Tex { t: gl.create_texture()?, f: gl.create_framebuffer()?, w: 0, h: 0 }) };
        let mut g = Gpu { vao: gl.create_vertex_array()?, blur: prog(BLUR)?, main: prog(FS)?, tex: [tex()?, tex()?, tex()?, tex()?] };
        g.tex[3].fit(gl, 4, 4); let ok = gl.check_framebuffer_status(glow::FRAMEBUFFER) == glow::FRAMEBUFFER_COMPLETE;
        gl.bind_framebuffer(glow::FRAMEBUFFER, None); if ok { Ok(g) } else { Err("framebuffer".into()) }
    }
    unsafe fn paint(&mut self, gl: &glow::Context, i: &egui::PaintCallbackInfo, k: &Glass) {
        let (s, [sw, sh]) = (i.pixels_per_point, i.screen_size_px.map(|x| x as i32));
        // khung tính bằng điểm ảnh, gốc ở góc dưới-trái như OpenGL
        let px = |r: egui::Rect| (r.left() * s, r.right() * s, sh as f32 - r.top() * s, sh as f32 - r.bottom() * s);
        let half = |r: egui::Rect| { let (l, r, t, b) = px(r); [(l + r) / 2.0, (t + b) / 2.0, (r - l) / 2.0, (t - b) / 2.0] };
        let ((l, r, t, b), bx) = (px(k.all()), half(k.r));
        let (mode, way) = match k.mode { Mode::Glass => (0, 0.0), Mode::Lens => (1, 0.0), Mode::Veil(d) => (2, d) };
        let m = (2.6 * k.blur).max(12.0) * s; let soft = if mode == 2 { 1.0 } else { (k.blur / 2.5).min(1.0) }; // độ mờ nhỏ thì pha dần với ảnh nét
        let (x0, y0) = (((l - m).max(0.0) as i32) & !3, ((b - m).max(0.0) as i32) & !3); // mốc chia hết cho 4 để hình mờ không rung khi kính di chuyển
        let (w, h) = (((r + m).ceil() as i32).min(sw) - x0, ((t + m).ceil() as i32).min(sh) - y0);
        if w < 4 || h < 4 { return; }
        let u = |p, n: &str| gl.get_uniform_location(p, n);
        gl.disable(glow::SCISSOR_TEST); gl.disable(glow::BLEND); gl.bind_vertex_array(Some(self.vao)); gl.active_texture(glow::TEXTURE0);
        let blit = |to: &mut Tex, from: Option<glow::Framebuffer>, a: [i32; 4], w: i32, h: i32, f| {
            to.fit(gl, w, h); gl.bind_framebuffer(glow::READ_FRAMEBUFFER, from); gl.bind_framebuffer(glow::DRAW_FRAMEBUFFER, Some(to.f));
            gl.blit_framebuffer(a[0], a[1], a[2], a[3], 0, 0, w, h, glow::COLOR_BUFFER_BIT, f);
        };
        let (w2, h2) = ((w + 1) / 2, (h + 1) / 2); let (w4, h4) = ((w2 + 1) / 2, (h2 + 1) / 2);
        let [t0, t1, t2, t3] = &mut self.tex;
        if soft < 1.0 { blit(t0, None, [x0, y0, x0 + w, y0 + h], w, h, glow::NEAREST); }
        if soft > 0.0 {
            blit(t1, None, [x0, y0, x0 + w, y0 + h], w2, h2, glow::LINEAR);
            blit(t2, Some(t1.f), [0, 0, w2, h2], w4, h4, glow::LINEAR);
            t3.fit(gl, w4, h4);
            gl.use_program(Some(self.blur)); gl.viewport(0, 0, w4, h4);
            gl.uniform_1_i32(u(self.blur, "t").as_ref(), 0); gl.uniform_4_f32(u(self.blur, "quad").as_ref(), -1.0, -1.0, 1.0, 1.0);
            gl.uniform_2_f32(u(self.blur, "lim").as_ref(), w4 as f32, h4 as f32); gl.uniform_1_f32(u(self.blur, "sg").as_ref(), (k.blur * s / 4.0).max(0.3));
            for (a, b, d) in [(&*t2, &*t3, (1.0, 0.0)), (&*t3, &*t2, (0.0, 1.0))] {
                gl.bind_framebuffer(glow::FRAMEBUFFER, Some(b.f)); gl.bind_texture(glow::TEXTURE_2D, Some(a.t));
                gl.uniform_2_f32(u(self.blur, "dir").as_ref(), d.0, d.1); gl.uniform_2_f32(u(self.blur, "sz").as_ref(), a.w as f32, a.h as f32);
                gl.draw_arrays(glow::TRIANGLE_STRIP, 0, 4);
            }
        }
        gl.bind_framebuffer(glow::FRAMEBUFFER, None); gl.viewport(0, 0, sw, sh); gl.enable(glow::SCISSOR_TEST); gl.enable(glow::BLEND); // pha màu và vùng cắt egui đã đặt sẵn
        let p = self.main; gl.use_program(Some(p));
        let (f1, f4) = (|n: &str, v: f32| gl.uniform_1_f32(u(p, n).as_ref(), v), |n: &str, a: f32, b: f32, c: f32, d: f32| gl.uniform_4_f32(u(p, n).as_ref(), a, b, c, d));
        gl.active_texture(glow::TEXTURE1); gl.bind_texture(glow::TEXTURE_2D, Some(t0.t)); gl.active_texture(glow::TEXTURE0); gl.bind_texture(glow::TEXTURE_2D, Some(t2.t));
        gl.uniform_1_i32(u(p, "tb").as_ref(), 0); gl.uniform_1_i32(u(p, "ts").as_ref(), 1); gl.uniform_1_i32(u(p, "mode").as_ref(), mode);
        f4("src", x0 as f32, y0 as f32, w as f32, h as f32); f4("tint", k.tint[0], k.tint[1], k.tint[2], k.tint[3]);
        gl.uniform_2_f32(u(p, "ub").as_ref(), w4 as f32 / (w * t2.w.max(1)) as f32, h4 as f32 / (h * t2.h.max(1)) as f32);
        gl.uniform_2_f32(u(p, "us").as_ref(), 1.0 / t0.w.max(1) as f32, 1.0 / t0.h.max(1) as f32);
        f4("box", bx[0], bx[1], bx[2], bx[3]); let q = k.b.map_or([0.0; 4], half); f4("box2", q[0] - bx[0], q[1] - bx[1], q[2], q[3]);
        gl.uniform_3_f32(u(p, "glow").as_ref(), k.glow[0] * s, sh as f32 - k.glow[1] * s, k.glow[2]);
        for (n, v) in [("cr", (k.cr * s).max(0.5)), ("px", s), ("bend", (k.bend * s).max(0.01)), ("lum", k.lum), ("shade", k.shade), ("vis", k.vis), ("dark", k.dark as u8 as f32), ("way", way), ("oval", k.oval), ("goo", k.goo), ("clr", k.clr), ("soft", soft)] { f1(n, v); }
        let e = if mode == 2 { 0.0 } else { 44.0 * s }; let nd = |v: f32, n: i32| v / n as f32 * 2.0 - 1.0;
        f4("quad", nd(l - e, sw), nd(b - e, sh), nd(r + e, sw), nd(t + e, sh));
        gl.draw_arrays(glow::TRIANGLE_STRIP, 0, 4);
    }
}
impl Tex {
    /// Đảm bảo đủ chỗ `w`×`h`; chỉ lớn lên, làm tròn 128 để khỏi cấp lại từng khung khi bảng đang nở.
    unsafe fn fit(&mut self, gl: &glow::Context, w: i32, h: i32) {
        if w <= self.w && h <= self.h { return; }
        (self.w, self.h) = ((w.max(self.w) + 127) & !127, (h.max(self.h) + 127) & !127);
        gl.bind_texture(glow::TEXTURE_2D, Some(self.t));
        gl.tex_image_2d(glow::TEXTURE_2D, 0, glow::RGBA8 as i32, self.w, self.h, 0, glow::RGBA, glow::UNSIGNED_BYTE, PixelUnpackData::Slice(None));
        for (k, v) in [(glow::TEXTURE_MIN_FILTER, glow::LINEAR), (glow::TEXTURE_MAG_FILTER, glow::LINEAR), (glow::TEXTURE_WRAP_S, glow::CLAMP_TO_EDGE), (glow::TEXTURE_WRAP_T, glow::CLAMP_TO_EDGE)] { gl.tex_parameter_i32(glow::TEXTURE_2D, k, v as i32); }
        gl.bind_framebuffer(glow::FRAMEBUFFER, Some(self.f));
        gl.framebuffer_texture_2d(glow::FRAMEBUFFER, glow::COLOR_ATTACHMENT0, glow::TEXTURE_2D, Some(self.t), 0);
    }
}
