/* Serpentine Floyd-Steinberg in linear light, nearest ink in OKLab. t: h*w*3 linear target (already in gamut). */
#include <math.h>
#include <stdlib.h>
static void lab(const float*c,float*o){float l=cbrtf(.4122214708f*c[0]+.5363325363f*c[1]+.0514459929f*c[2]),m=cbrtf(.2119034982f*c[0]+.6806995451f*c[1]+.1073969566f*c[2]),s=cbrtf(.0883024619f*c[0]+.2817188376f*c[1]+.6299787005f*c[2]);
o[0]=.2104542553f*l+.793617785f*m-.0040720468f*s;o[1]=1.9779984951f*l-2.428592205f*m+.4505937099f*s;o[2]=.0259040371f*l+.7827717662f*m-.808675766f*s;}
void fs(const float*t,int w,int h,const float*ink,int n,unsigned char*out){
 float L[16][3];for(int k=0;k<n;k++)lab(ink+3*k,L[k]);
 float*e=calloc((size_t)(w+2)*6,sizeof(float));
 for(int y=0;y<h;y++){float*a=e+(y&1)*(w+2)*3,*b=e+(!(y&1))*(w+2)*3;for(int i=0;i<(w+2)*3;i++)b[i]=0;int d=y&1?-1:1;
  for(int s=0;s<w;s++){int x=d>0?s:w-1-s;float c[3],q[3];for(int j=0;j<3;j++){float v=t[(y*(long)w+x)*3+j]+a[(x+1)*3+j];c[j]=v<-.1f?-.1f:v>1.1f?1.1f:v;}
   lab(c,q);int best=0;float bd=1e9f;for(int k=0;k<n;k++){float A=q[0]-L[k][0],B=q[1]-L[k][1],C=q[2]-L[k][2],D=A*A+B*B+C*C;if(D<bd){bd=D;best=k;}}
   out[y*(long)w+x]=best;for(int j=0;j<3;j++){float r=c[j]-ink[best*3+j];a[(x+1+d)*3+j]+=r*7/16;b[(x+1-d)*3+j]+=r*3/16;b[(x+1)*3+j]+=r*5/16;b[(x+1+d)*3+j]+=r/16;}}}
 free(e);}
