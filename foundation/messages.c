// Test aid: logs the text of Kdenlive message boxes instead of showing them, so a hidden run cannot block.
#include <stdio.h>
typedef struct { void *d; const unsigned short *p; long n; } QStr;
static void out(const char *k, const QStr *s){ fprintf(stderr,"\n@@%s: ",k); for(long i=0;i<s->n;i++) fputc(s->p[i]<128?(s->p[i]=='\n'?' ':s->p[i]):'?',stderr); fprintf(stderr," @@\n"); fflush(stderr);}
void _ZN11KMessageBox11informationEP7QWidgetRK7QStringS4_S4_6QFlagsINS_6OptionEE(void*w,const QStr*t,void*a,void*b,int o){out("INFO",t);}
void _ZN11KMessageBox5errorEP7QWidgetRK7QStringS4_6QFlagsINS_6OptionEE(void*w,const QStr*t,void*a,int o){out("ERROR",t);}
void _ZN11KMessageBox13detailedErrorEP7QWidgetRK7QStringS4_S4_6QFlagsINS_6OptionEE(void*w,const QStr*t,const QStr*d,void*b,int o){out("ERROR",t);out("DETAIL",d);}
void _ZN11KMessageBox9errorListEP7QWidgetRK7QStringRK5QListIS2_ES4_6QFlagsINS_6OptionEE(void*w,const QStr*t,void*l,void*b,int o){out("ERROR",t);}
