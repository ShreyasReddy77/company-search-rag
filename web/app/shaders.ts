// The drawing of the approved sample (docs/DESIGN-REFS.md), in GLSL. Short names on purpose: the browser gets it as it stands.
// R: size in pixels, T: time, S: depth of the dive (0 sky, 1 deep), Y0: the waterline, D: pixels per CSS pixel, M: the word,
// L0 and L1: the place and size of the two clouds, Q: those of the question.
// Windows writes out a loop whose length it knows, and then needs many times as long to make the program. So the rocks share one loop,
// and the noise is worked out in two batches, a and b, whose length hangs on N, which is always 1.
export const SEA_VERTEX = `#version 300 es
in vec2 q;void main(){gl_Position=vec4(q,0,1);}`;

export const SEA_FRAGMENT = `#version 300 es
precision highp float;
uniform vec2 R;uniform float T,S,Y0;uniform int N;uniform sampler2D M;uniform vec4 L0,L1,Q;out vec4 o;
const vec3 INK=vec3(.10,.42,.55);
float h1(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
vec2 h2(vec2 p){float n=h1(p);return vec2(n,h1(p+n+7.1));}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h1(i),h1(i+vec2(1,0)),f.x),mix(h1(i+vec2(0,1)),h1(i+1.),f.x),f.y);}
float fbm(vec2 p){return vn(p)*.55+vn(p*2.1+3.7)*.29+vn(p*4.3+9.2)*.16;}
vec3 vor(vec2 p){vec2 i=floor(p),f=fract(p);float a=9.,b=9.,id=0.;for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++){vec2 g=vec2(x,y),h=h2(i+g);vec2 r=g+.5+.38*sin(T*.28+6.28*h)-f;float d=dot(r,r);if(d<a){b=a;a=d;id=h.x;}else if(d<b)b=d;}return vec3(sqrt(a),sqrt(b),id);}
float st(float e,float x){float w=fwidth(x)*.8+1e-4;return smoothstep(e-w,e+w,x);}
vec3 pal(float k,float x,float d){ // painted water colours
 vec3 c=vec3(.27,.65,.78);
 c=mix(c,vec3(.17,.56,.72),step(.22,k));c=mix(c,vec3(.36,.75,.80),step(.42,k));
 c=mix(c,vec3(.47,.72,.68),step(.60,k));c=mix(c,vec3(.66,.83,.77),step(.76,k));c=mix(c,vec3(.95,.92,.80),step(.945,k));return c;}
vec4 rock(vec2 p,vec2 c,vec2 r,float s){vec2 q=(p-c)/r;float n=fbm(q*1.7+s),n2=fbm(q*4.+s*3.);
 float d=length(q*vec2(1.,q.y>0.?.8:1.))-1.+(n-.5)*.55+(n2-.5)*.10;
 float l=-q.y*.55+(n-.5)*1.5+(n2-.5)*.7+q.x*.12*sign(-c.x);
 vec3 k=vec3(.17,.55,.70);k=mix(k,vec3(.31,.68,.79),st(-.22,l));k=mix(k,vec3(.60,.76,.82),st(.18,l));
 k=mix(k,vec3(.90,.66,.63),st(.47,l+(fbm(q*2.3+s+9.)-.5)*.9)*st(.1,l));
 float ca=abs(vn(q*vec2(3.,6.)+vec2(T*.13,s))-.5);k=mix(k,vec3(.96,.91,.79),(1.-st(.035,ca))*st(.42,l)*.85);
 k=mix(k,INK,(1.-st(.030,abs(d+.03)))*.55);return vec4(k,1.-st(0.,d));}
float beam(vec2 p,vec4 L){float w=L.z*(.42+.34*smoothstep(-.1,1.,p.y));float x=abs(p.x-L.x)/w;float f=exp(-x*x*3.2);
 float str=.75+.25*vn(vec2(p.x*22.,T*.12));return f*str*(1.-smoothstep(L.y,L.y+L.w*.62,p.y));} // ends at the lamp: text stands below it
void main(){
 vec2 p=vec2((gl_FragCoord.x-.5*R.x)/R.y,1.-gl_FragCoord.y/R.y);float asp=R.x/R.y;
 float dive=S*1.55,ys=Y0-dive;
 float fl=p.y+S*1.5,zf=1./max(fl-.66,.05);vec2 fq=vec2(p.x*zf*2.6,zf*5.5);
 vec2 at[8]=vec2[8](vec2(p.x*3.5-T*.10,T*.12),vec2(p.x*7.,p.y*16.-T*.2),p*4.+T*.07,p*3.2-T*.05,p*6.,fq*.9+T*.08,fq*.9-T*.07,vec2(p.x*1.6+T*.012,p.y*2.6-T*.02));float a[8];for(int i=0;i<8*N;i++)a[i]=fbm(at[i]);
 float wv=.011*sin(p.x*5.+T*.5)+.008*sin(p.x*11.-T*.7)+.022*(a[0]-.5);
 float d=p.y-ys-wv;
 vec3 sky=mix(vec3(.957,.972,.955),vec3(.90,.953,.945),clamp((p.y+dive)/Y0,0.,1.));
 vec3 c=sky;
 // letters: same water seen through them; they stretch and sway as you sink
 float up=ys-p.y;vec2 lp=vec2(p.x,p.y+dive);lp.y=Y0-(Y0-lp.y)/(1.+S*2.6);
 lp.x+=sin(lp.y*17.+T*.6)*(.0016+S*.10)+S*.35*(Y0-lp.y)*p.x;
 vec2 rip=vec2(a[1]-.5,0.)*smoothstep(-.07,.05,d)*.07;
 vec2 muv=vec2((lp.x+rip.x)/asp+.5,lp.y);
 vec2 mk=(muv.x>0.&&muv.x<1.&&muv.y>0.&&muv.y<1.)?texture(M,muv).rg:vec2(0.);
 float hz=.27;float near=clamp(1.-d/hz,0.,1.);
 float z=.17/(hz-min(d,hz-.022));vec2 u=vec2(p.x*z*8.6,z*12.5-T*.06);
 vec2 lq=vec2(p.x*3.1+1.1*a[2],(p.y+dive)*5.+1.4*a[3]);
 fq+=(vec2(a[5],a[6])-.5)*2.2;
 vec2 bt[9]=vec2[9](lq*1.25,lq*1.9+4.,vec2(p.x*8.-T*.13,(p.y+dive)*30.+T*.05)+a[4]*2.,u*.8+T*.05,u*.8+5.,vec2(p.x*7.,z*2.2),vec2(p.x*2.2+3.,z*1.4),vec2(p.x*9.,d*24.-T*.16),fq*.7+3.);float b[9];for(int i=0;i<9*N;i++)b[i]=fbm(bt[i]);
 float lk=fract(b[0]*2.3+.08*sin(T*.15));vec3 lc=pal(lk,p.x,0.);
 lc=mix(lc,vec3(.22,.60,.56),.35);lc=mix(lc,vec3(.93,.92,.82),st(.80,b[1]*1.15)*.8);
 lc=mix(lc,vec3(.15,.53,.67),smoothstep(.17,0.,up)*.55);
 float body=st(.5,mk.r),edge=body*(1.-st(.5,mk.g));
 lc=mix(lc,INK,edge*.85);
 // loose splashes above the line
 float sp=b[2];
 float spl=st(.455+clamp(-d,0.,1.)*mix(3.,1.,clamp(asp,0.,1.))*(5.6+3.*vn(vec2(p.x*3.+T*.06,2.))),sp)*step(d,.0);
 // under the surface
 vec3 w=mix(vec3(.45,.78,.80),vec3(.13,.60,.72),clamp(abs(p.x)*.95+(d-.25)*.25,0.,1.));
 u+=(vec2(b[3],b[4])-.5)*1.5;
 vec3 v=vor(u);float kk=fract(v.z*1.7+.18*vn(p*4.));vec3 cc=pal(kk,p.x,d);
 float side=abs(p.x)/asp+.22*(b[5]-.5); // where coral and green begin, not along a straight line
 float cor=smoothstep(.52,.62,b[6])*smoothstep(.23,.29,side);cc=mix(cc,vec3(.91,.67,.63),cor*step(.35,v.z));
 cc=mix(cc,vec3(.58,.79,.36),step(.86,v.z)*smoothstep(.255,.295,side)*.85);
 float ln=v.y-v.x;cc=mix(INK*1.05,cc,smoothstep(.015,.075+.12*(1.-near),ln)*.6+.4);
 w=mix(w,cc,smoothstep(.0,.45,near)*.96);
 float sun=exp(-pow(length(vec2(p.x*1.0,(d-.10)*2.3)),2.)*13.)*(.55+.8*b[7]);w=mix(w,vec3(.70,.94,.92),clamp(st(.30,sun)*.34+st(.52,sun)*.24+st(.70,sun)*.22,0.,.8)*(.72+.28*st(.5,fbm(u*1.3+T*.05))));
 // seabed and rocks, nearer ones pass faster
 float s1=S*1.05,s2=S*1.5,s3=S*2.3;
 {float bed=smoothstep(.84,.90,fl+.02*sin(p.x*4.))*(1.-smoothstep(.18,.5,S));float ca=abs(vn(fq*1.5)-.5);vec3 f=mix(vec3(.42,.76,.80),vec3(.93,.91,.80),(1.-st(.045,ca))*.85);f=mix(f,vec3(.33,.69,.77),st(.60,b[8])*.6);w=mix(w,f,bed);}
 float X=min(asp*.5,.95),W=min(1.,.3+asp*.55);
 // shafts of light
 float ray=0.;for(int i=0;i<13;i++){float fi=float(i),r=h1(vec2(fi,3.7));float a=(fi/12.-.5)*1.75+(r-.5)*.12+.03*sin(T*.07+fi*2.);float sy=.03+.17*r;
  vec2 q=vec2(p.x-a*.42-a*(d-sy)*1.05,d-sy);float len=.16+.26*h1(vec2(fi,9.1));float wd=.0016+.0045*h1(vec2(fi,1.3));
  float al=smoothstep(wd+.0025,wd,abs(q.x))*smoothstep(0.,.05,q.y)*(1.-smoothstep(len*.3,len,q.y));ray+=al*(.35+.35*sin(T*.21+fi*1.9));}
 float dk=smoothstep(.20,.66,S);
 vec3 dp=vec3(0.);if(dk>0.){dp=mix(vec3(.050,.36,.44),vec3(.022,.165,.215),smoothstep(-.1,.75,p.y));dp*=1.-.28*smoothstep(.2,1.,abs(p.x)/asp*2.);
  dp*=.90+.24*a[7];
  float calm=mix(.5,1.,smoothstep(-.02,.24,length(max(abs(p-Q.xy)-Q.zw,0.)))); // little light behind the question
  float bl=beam(p,L0)*calm,br=beam(p,L1)*.62*calm;dp+=vec3(.30,.47,.44)*bl*.62+vec3(.20,.42,.46)*br*.55;
  float fy=.955;float bed=smoothstep(fy-.03,fy+.02,p.y+.02*sin(p.x*3.));float ca=abs(vn(vec2(p.x*6.+a[2]*2.,(p.y)*42.+T*.08))-.5);
  dp=mix(dp,dp*1.22+vec3(.03,.06,.05)*(1.-smoothstep(.02,.14,ca)),bed);}
 // the rocks, far ones first: middle, size, seed, and how much of the water behind shows through. The last two stand in the deep.
 vec4 ro[9]=vec4[9](vec4(-X*.40,.815-s1,.13*W,.075),vec4(X*.42,.81-s1,.15*W,.085),vec4(-X*.90,.79-s1,.25*W,.13),vec4(X*.96,.78-s1,.24*W,.14),vec4(X*.07,.93-s2,.16*W,.065),vec4(-X*.97,.985-s3,.30*W,.17),vec4(X*.95,.975-s3,.33*W,.17),vec4(-X,1.02+(1.-S)*.9,.24,.20),vec4(X,1.03+(1.-S)*.9,.27,.18));
 float se[9]=float[9](1.3,4.1,7.7,2.9,5.6,3.4,8.2,6.4,1.9),be[9]=float[9](.52,.48,.30,.30,0.,0.,0.,0.,0.);
 for(int i=dk<1.?0:7;i<(dk>0.?9:7);i++){if(i==5)w=mix(w,vec3(.98,.95,.84),clamp(ray,0.,.62));
  vec4 k=rock(p,ro[i].xy,ro[i].zw,se[i]);
  if(i<7)w=mix(w,mix(k.rgb,w,be[i]),k.a);else dp=mix(dp,k.rgb*vec3(.16,.27,.31),k.a);}
 // slow glints near the light
 for(int i=0;i<9;i++){float fi=float(i);vec2 g=vec2((h1(vec2(fi,5.))-.5)*.9,.05+.26*h1(vec2(fi,8.)));vec2 q=abs(vec2(p.x-g.x,d-g.y));float sz=.012+.016*h1(vec2(fi,2.));float al=smoothstep(.35,1.,sin(T*.33+fi*2.4));float s4=smoothstep(1.,.0,pow(q.x/sz,.55)+pow(q.y/sz,.55));w=mix(w,vec3(.98,1.,.95),clamp(s4*2.2,0.,1.)*al*.9);}
 // surface film
 w=mix(w,vec3(.93,.97,.93),(1.-st(.004,abs(d-.003)))*.8);
 // put air and water together
 float under=st(0.,d);c=mix(c,lc,body*(1.-under));
 vec3 spc=mix(pal(fract(sp*5.),p.x,0.),INK,(1.-st(.475+clamp(-d,0.,1.)*mix(3.,1.,clamp(asp,0.,1.))*(5.6+3.*vn(vec2(p.x*3.+T*.06,2.))),sp))*.7);c=mix(c,spc,spl*.92);
 c=mix(c,w,under);c=mix(c,mix(w,lc,.75),body*under*(1.-smoothstep(.0,.055,d)));
 c=mix(c,dp,dk);
 o=vec4(c+(h1(gl_FragCoord.xy)-.5)/200.,1);}`;

export const LIGHT_VERTEX = `#version 300 es
precision highp float;in vec4 a;in float b;uniform vec2 R;uniform float T,S0,Y0,D;uniform vec2 A;uniform vec4 L0,L1;out vec4 c;out float gold;
void main(){ // a: random xyz + which cloud, b: 1 for the light that holds the answer, A: how far each cloud has gathered
 float who=step(.5,a.w);float S=S0*mix(A.x,A.y,who);vec4 L=who>.5?L1:L0;float t=T*.16+who*4.;
 float th=a.x*6.2831,ph=acos(2.*a.y-1.),r=pow(a.z,.42);vec3 q=r*vec3(sin(ph)*cos(th),cos(ph),sin(ph)*sin(th));
 q.x+=.34*sin(q.y*2.6+t)+.12*sin(q.z*6.-t*1.3);q.y+=.24*sin(q.x*2.3-t*.8)+.10*cos(q.z*5.+t);q.z+=.30*sin(q.y*3.1+t*.7);q*=.82;
 float ca=cos(t*.5),sa=sin(t*.5);q.xz=mat2(ca,-sa,sa,ca)*q.xz;
 float asp=R.x/R.y;float gr=smoothstep(.48,.97,S-.10*a.y);
 vec2 home=L.xy-vec2(0.,L.w*.06)+vec2(q.x*.56,.47*tanh(q.y*1.05))*(1.+q.z*.10)*L.w;
 vec2 far=vec2((a.x-.5)*asp*1.2,Y0+.06+a.y*(1.1)-S*(.7+a.z*.8)+.02*sin(T*.3+a.z*30.));if(S>.3)far.y=mix(far.y,mix(-.1,1.1,a.y),smoothstep(.3,.7,S));
 vec2 p=mix(far,home,gr*gr*(3.-2.*gr));
 float al=mix(.0,1.,smoothstep(.12,.6,S));al*=.5+.5*smoothstep(-.8,.8,q.z);
 float sz=mix(2.1,4.4,pow(a.x*a.y,1.5)*2.)*(1.+q.z*.35);vec3 k=mix(vec3(.62,.88,.88),vec3(.95,.97,.90),a.y);
 if(a.x>.985){sz*=2.2;}
 gold=b;if(b>.5){p=mix(far,L.xy+vec2(.018*sin(T*.4),.014*cos(T*.33)),gr);sz=64.+5.*sin(T*.9);al=smoothstep(.45,.9,S);}
 c=vec4(k,al);gl_PointSize=sz*D*clamp(R.y/D/800.,.75,1.4);gl_Position=vec4(p.x/asp*2.,1.-p.y*2.,0,1);}`;

export const LIGHT_FRAGMENT = `#version 300 es
precision highp float;in vec4 c;in float gold;out vec4 o;
void main(){float d=length(gl_PointCoord-.5)*2.;
 // The others add their light to the water. The gold one covers it, or the bright water behind would turn it white.
 if(gold>.5){float core=smoothstep(.30,.16,d),halo=pow(max(0.,1.-d),2.2);
  vec3 k=mix(vec3(1.,.75,.27),vec3(1.,.93,.66),smoothstep(.24,.0,d));float cover=max(core,halo*.8);o=vec4(k*cover,cover)*c.a;return;}
 float a=pow(max(0.,1.-d),1.6)*1.5;o=vec4(c.rgb*a*c.a,0.);}`;
