/* Color Direct Binary Search (Analoui & Allebach 1992; Agar & Allebach 2005): from a starting dither, change or swap inks while that lowers
   the error left after an eye-model blur. e = shown - target in YyCxCz (linear light); brightness has a narrow blur, color a wide one.
   lock!=0 pixels (text) never change but still count as error, so the dots around them compensate. */
#include <math.h>
#include <stdlib.h>
static int mk(float s,float**k){int r=(int)ceilf(2.6f*s);float*g=malloc((2*r+1)*sizeof*g),t=0;for(int i=-r;i<=r;i++)t+=g[i+r]=expf(-i*i/(2*s*s));for(int i=0;i<=2*r;i++)g[i]/=t;*k=g;return r;}
int dbs(const float*tgt,int w,int h,const float*ink,int n,const unsigned char*lock,float sy,float sc,float wy,float lam,int passes,unsigned char*q){
 long N=(long)w*h;float*k[2];int r[2]={mk(sy*1.41421f,&k[0]),mk(sc*1.41421f,&k[1])};float W[3]={wy,1,1};lam*=wy*k[0][r[0]]*k[0][r[0]];
#define GAP(b,m) (lam*(ink[(b)*3]-tgt[(m)*3])*(ink[(b)*3]-tgt[(m)*3]))   /* brightness gap between a dot and its target: isolated specks cost extra */
 float*c=calloc(N*3,4),*tmp=malloc(N*4),*e=malloc(N*4);
 for(int a=0;a<3;a++){float*K=k[a>0];int R=r[a>0];for(long i=0;i<N;i++)e[i]=ink[q[i]*3+a]-tgt[i*3+a];
  for(int y=0;y<h;y++)for(int x=0;x<w;x++){float s=0;int lo=x<R?-x:-R,hi=x+R>=w?w-1-x:R;for(int d=lo;d<=hi;d++)s+=K[d+R]*e[(long)y*w+x+d];tmp[(long)y*w+x]=s;}
  for(int y=0;y<h;y++){int lo=y<R?-y:-R,hi=y+R>=h?h-1-y:R;for(int d=lo;d<=hi;d++){float g=K[d+R];const float*t=tmp+(long)(y+d)*w;for(int x=0;x<w;x++)c[((long)y*w+x)*3+a]+=g*t[x];}}}
 free(tmp);free(e);int total=0;
 for(int p=0;p<passes;p++){int acc=0;
  for(int y=0;y<h;y++)for(int xx=0;xx<w;xx++){int x=p&1?w-1-xx:xx;long i=(long)y*w+x;if(lock[i])continue;int a=q[i];float best=-1e-4f;int bk=-1;long bj=-1;const float*C=c+i*3;
   for(int b=0;b<n;b++)if(b!=a){float E=GAP(b,i)-GAP(a,i);for(int j=0;j<3;j++){float d=ink[b*3+j]-ink[a*3+j],K0=k[j>0][r[j>0]];E+=W[j]*d*(d*K0*K0+2*C[j]);}if(E<best){best=E;bk=b;bj=-1;}}
   for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++){int X=x+dx,Y=y+dy;if((!dx&&!dy)||X<0||Y<0||X>=w||Y>=h)continue;long m=(long)Y*w+X;int b=q[m];if(b==a||lock[m])continue;float E=GAP(b,i)-GAP(a,i)+GAP(a,m)-GAP(b,m);
    for(int j=0;j<3;j++){float*K=k[j>0];int R=r[j>0];float d=ink[b*3+j]-ink[a*3+j];E+=W[j]*2*d*(d*(K[R]*K[R]-K[R+dx]*K[R+dy])+C[j]-c[m*3+j]);}if(E<best){best=E;bk=b;bj=m;}}
   if(bk<0)continue;acc++;
   for(int t=0;t<(bj>=0?2:1);t++){long m=t?bj:i;int X0=m%w,Y0=m/w;for(int j=0;j<3;j++){float d=(t?-1:1)*(ink[bk*3+j]-ink[a*3+j]);float*K=k[j>0];int R=r[j>0];
     for(int v=Y0<R?-Y0:-R;v<=R&&Y0+v<h;v++){float g=d*K[v+R];float*z=c+((long)(Y0+v)*w)*3+j;for(int u=X0<R?-X0:-R;u<=R&&X0+u<w;u++)z[(X0+u)*3]+=g*K[u+R];}}}
   q[i]=bk;if(bj>=0)q[bj]=a;}
  total+=acc;if(acc<N/500)break;}
 free(c);free(k[0]);free(k[1]);return total;}
