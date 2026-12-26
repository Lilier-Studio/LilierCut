// Lilier's own RGBA filter. FFmpeg owns decoding, timestamps and composition.
// A private local pipe carries one frame per message, with no intermediate video.
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#define API extern "C" __declspec(dllexport)
struct Info { const char *name,*author; int kind,model,api,major,minor,params; const char *description; };
struct Control { const char *name; int type; const char *description; };
struct Session { uint32_t w,h; HANDLE pipe; char config[97]; };
static void fail() {
    fprintf(stderr,"Lilier: frame processor disconnected (%lu)\n", GetLastError());
    fflush(stderr);
    ExitProcess(123);
}
API int f0r_init(){return 1;}
API void f0r_deinit(){}
API void f0r_get_plugin_info(Info *p){*p={"Lilier Frames","Lilier Cut",0,1,1,1,0,1,"Local frame processing"};}
API void f0r_get_param_info(Control *p,int){*p={"Session",4,"Local session"};}
API Session* f0r_construct(unsigned w,unsigned h){
    auto s=(Session*)calloc(1,sizeof(Session));
    if(s) {s->w=w;s->h=h;}
    return s;
}
API void f0r_destruct(Session *s){
    if(s && s->pipe) CloseHandle(s->pipe);
    free(s);
}
API void f0r_set_param_value(Session *s,char **v,int){
    if(!v || !*v || strlen(*v)!=96 || strspn(*v,"0123456789abcdef")!=96) fail();
    memcpy(s->config,*v,97);
}
API void f0r_get_param_value(Session *s,char **v,int){*v=s->config;}
static void send(Session *s,const void *data,DWORD bytes){
    DWORD n;
    if(!WriteFile(s->pipe,data,bytes,&n,NULL)||n!=bytes) fail();
}
API void f0r_update(Session *s,double time,const void *in,void *out){
    if(!s->pipe){
        char name[96];
        snprintf(name,sizeof(name),"\\\\.\\pipe\\lilier-%.32s",s->config);
        for(int i=0;i<40;i++){
            s->pipe=CreateFileA(name,GENERIC_READ|GENERIC_WRITE,0,NULL,OPEN_EXISTING,
                                SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION,NULL);
            if(s->pipe!=INVALID_HANDLE_VALUE) break;
            WaitNamedPipeA(name,250);
            Sleep(5);
        }
        if(s->pipe==INVALID_HANDLE_VALUE) fail();
        send(s,s->config+32,64);
        send(s,&s->w,8);
    }
    DWORD bytes=s->w*s->h*4,n;
    send(s,&time,sizeof(time));
    send(s,in,bytes);
    if(!ReadFile(s->pipe,out,bytes,&n,NULL)||n!=bytes) fail();
}
