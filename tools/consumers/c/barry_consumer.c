// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/**
 * @file
 * Persistent raw-grayscale protocol consumer of the C ABI, not another reader.
 * One sequential scanner and fixed 128-record buffers serve repeated requests.
 * Protocol counts are byte counts; binary matrix payloads and additional
 * DataBar packets are separate from UTF-8 scanner text. Input buffers remain
 * allocated through synchronous return; results reside in Consumer storage.
 */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "barry.h"
#include <ctype.h>
#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <wchar.h>
typedef wchar_t ArgChar;
#define ARG(s) L##s
#define argcmp wcscmp
#define argtoul wcstoul
#define consumer_main wmain
#else
#include <sys/types.h>
#include <time.h>
#ifdef BARRY_CONSUMER_SHARED
#include <dlfcn.h>
#endif
typedef char ArgChar;
#define ARG(s) s
#define argcmp strcmp
#define argtoul strtoul
#define consumer_main main
#endif

enum { CONSUMER_ABI_VERSION=16, RAW_PROTOCOL_VERSION=11, OPTIONS_CONTRACT_VERSION=6, NATIVE_MASK=0xfee70 };
_Static_assert(sizeof(BarryDataBarInfo)==720,"DataBar ABI arm size");
_Static_assert(sizeof(BarryDotCodeECI)==8 && sizeof(BarryDotCodeInfo)==9612,"DotCode ABI arm size");
_Static_assert(sizeof(BarryEanUpcInfo)==2 && sizeof(BarryItfInfo)==1 && _Alignof(BarryItfInfo)==1,"linear ABI arm sizes");
_Static_assert(sizeof(BarryHanXinInfo)==25268 && sizeof(BarryHanXinECI)==8
    && offsetof(BarryHanXinInfo,eci_controls)==7860 && offsetof(BarryHanXinECI,assignment)==4,
    "Han Xin ABI arm layout");
_Static_assert(sizeof(BarrySymbologySelection)==40 && _Alignof(BarrySymbologySelection)==4
    && offsetof(BarrySymbologySelection,enabled)==0 && offsetof(BarrySymbologySelection,ean_upc_subtypes)==4
    && offsetof(BarrySymbologySelection,supplement_policy)==8 && offsetof(BarrySymbologySelection,itf_subtypes)==12
    && offsetof(BarrySymbologySelection,itf_min_length)==16 && offsetof(BarrySymbologySelection,itf_max_length)==20
    && offsetof(BarrySymbologySelection,qr_subtypes)==24 && offsetof(BarrySymbologySelection,pdf417_subtypes)==28
    && offsetof(BarrySymbologySelection,databar_subtypes)==32
    && offsetof(BarrySymbologySelection,databar_read_linked_component)==36,"ABI16 selection layout");
_Static_assert(sizeof(BarryQRInfo)==40 && _Alignof(BarryQRInfo)==4
    && offsetof(BarryQRInfo,sequence_parity)==32 && offsetof(BarryQRInfo,subtype)==36,"ABI16 QR layout");
#if UINTPTR_MAX == UINT64_MAX
_Static_assert(sizeof(BarryBarcode)==42632 && _Alignof(BarryBarcode)==8
    && offsetof(BarryBarcode,qr_info)==13168 && offsetof(BarryBarcode,dm_payload)==13208
    && offsetof(BarryBarcode,dm_info)==17308 && offsetof(BarryBarcode,pdf417_info)==17360
    && offsetof(BarryBarcode,dotcode_info)==17360 && offsetof(BarryBarcode,ean_upc_info)==17360
    && offsetof(BarryBarcode,itf_info)==17360 && offsetof(BarryBarcode,han_xin_info)==17360,
    "ABI16 record stride and union offset");
#endif

/* Sixteen TAB fields: width,height,stride,budget,mask,retail subtypes,policy,
 * ITF subtypes,minimum,maximum,QR/PDF417/DataBar subtypes,read linked component,cap,absolute raw path.
 * --decode-regions adds an absolute JSON file of eight-number quads.
 * Budget 0 is unlimited; positive uint64 milliseconds select an explicit timeout.
 * --ready may precede/follow the operation: readiness follows construction,
 * and clean EOF is acknowledged only after releasing the scanner. */
typedef enum { SCAN, LOCALIZE, SUPPLIED } Mode;
typedef struct {Mode mode;int ready,test;uint32_t participants;} Options;
typedef struct {
    BarryScanner *scanner;
    BarryBarcode barcodes[128];
    BarryRegion regions[128], inputs[128];
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization, outer;
    BarryExecutionInfo execution;
    BarrySymbologySelection selection;
} Consumer;
static const char *stops[]={"complete","deadline","region_limit","work_limit"};
static const char *const symbologies[]={NULL,NULL,NULL,NULL,NULL,"CODE_128","CODE_39","CODE_93",NULL,NULL,
    "QR_CODE","DATA_MATRIX","PDF417",NULL,"AZTEC","MAXICODE","GS1_DATABAR","DOTCODE","EAN_UPC","ITF","HAN_XIN"};
static const char *const ean_upc_subtypes[]={NULL,"EAN_13","EAN_8","UPC_A","UPC_E"};
static const char *const itf_subtypes[]={NULL,"STANDARD","IATA_2_OF_5","ITF_14"};
static const char *const qr_subtypes[]={NULL,"MODEL_1","MODEL_2","MICRO_QR"};
static const char *const qr_levels[]={"L","M","Q","H","DETECTION_ONLY"};
static const BarryPdf417Info absent_pdf417={.error_correction_level=-1,.eci=-1,.macro_segment_index=-1};
/** Sample the consumer's monotonic clock for outer elapsed time in seconds. */
#ifdef _WIN32
static double counter_seconds;
#endif
static double now(void) {
#ifdef _WIN32
    LARGE_INTEGER counter;
    if(!QueryPerformanceCounter(&counter)){fputs("QueryPerformanceCounter failed\n",stderr);exit(1);}
    return (double)counter.QuadPart*counter_seconds;
#else
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)!=0){perror("clock_gettime");exit(1);}
    return (double)t.tv_sec+(double)t.tv_nsec/1e9;
#endif
}
/** Escape counted UTF-8 without losing embedded NUL/control bytes. */
static void json_text(const char *text,size_t length) {
    putchar('"');
    for(size_t i=0;i<length;i++) {
        unsigned char c=(unsigned char)text[i];
        if(c=='"')fputs("\\\"",stdout);
        else if(c=='\\')fputs("\\\\",stdout);
        else if(c<32 || c==127)printf("\\u%04x",(unsigned)c);
        else putchar(c); /* Validated UTF-8 bytes are emitted unchanged. */
    }
    putchar('"');
}
static void json_string(const char *text){json_text(text,strlen(text));}
static void json_error(const char *message){fputs("{\"error\":",stdout);json_string(message);puts("}");fflush(stdout);}
static int fail(char *error,const char *message){if(error!=message)snprintf(error,256,"%s",message);return 0;}

#ifdef _WIN32
static int path_separator(wchar_t c){return c==L'\\' || c==L'/';}
static int drive_absolute(const wchar_t *path) {
    return ((path[0]>=L'A' && path[0]<=L'Z') || (path[0]>=L'a' && path[0]<=L'z'))
        && path[1]==L':' && path_separator(path[2]);
}
#endif
/** Accept a fully qualified file path, never a drive-relative or device path. */
static int valid_path(const ArgChar *path) {
    for(const ArgChar *p=path;*p;p++)if((uint32_t)(unsigned)*p<32 || *p==127)return 0;
#ifdef _WIN32
    if(drive_absolute(path))return 1;
    if(!path_separator(path[0]) || !path_separator(path[1]))return 0;
    path+=2;
    if((path[0]==L'?' || path[0]==L'.') && path_separator(path[1])) {
        if(path[0]==L'.')return 0;
        path+=2;
        if(drive_absolute(path))return 1;
        if(!((path[0]==L'U' || path[0]==L'u') && (path[1]==L'N' || path[1]==L'n')
            && (path[2]==L'C' || path[2]==L'c') && path_separator(path[3])))return 0;
        path+=4;
    }
    if(!*path || path_separator(*path))return 0;
    while(*path && !path_separator(*path))path++;
    return *path && path[1] && !path_separator(path[1]); /* UNC requires a server and share. */
#else
    return path[0]=='/';
#endif
}

#ifdef BARRY_CONSUMER_SHARED
/* The header provides default-selection and several metadata accessors inline.
 * Resolve every external ABI function used below before constructing a scanner. */
#define BARRY_CONSUMER_SYMBOLS(X) \
    X(barry_abi_version) X(barry_options_contract_version) X(barry_supported_symbologies) \
    X(barry_scanner_new) X(barry_scanner_free) X(barry_scanner_execution_info) \
    X(barry_scan_gray) X(barry_find_regions_gray) X(barry_decode_regions_gray) \
    X(barry_barcode_data_bar) X(barry_barcode_dotcode) X(barry_barcode_ean_upc) X(barry_barcode_itf) \
    X(barry_barcode_han_xin)
#define DECLARE(name) static __typeof__(&name) loaded_##name;
BARRY_CONSUMER_SYMBOLS(DECLARE)
#undef DECLARE
#ifdef _WIN32
typedef HMODULE NativeLibrary;
#define native_symbol GetProcAddress
#define close_library FreeLibrary
#else
typedef void *NativeLibrary;
#define native_symbol dlsym
#define close_library dlclose
#endif

static NativeLibrary open_library(const ArgChar *path,char *error) {
#ifdef _WIN32
    /* The file is named by its full path. Its audited dependencies are system DLLs. */
    NativeLibrary library=LoadLibraryExW(path,NULL,LOAD_LIBRARY_SEARCH_SYSTEM32);
#else
    int mode=RTLD_NOW|RTLD_LOCAL;
#ifdef RTLD_FIRST
    mode|=RTLD_FIRST;
#endif
    NativeLibrary library=dlopen(path,mode);
#endif
    if(!library){fail(error,"cannot load specified Barry library");return NULL;}
#define RESOLVE(name) \
    loaded_##name=(__typeof__(loaded_##name))native_symbol(library,#name); \
    if(!loaded_##name){close_library(library);fail(error,"Barry library missing ABI symbol: " #name);return NULL;}
    BARRY_CONSUMER_SYMBOLS(RESOLVE)
#undef RESOLVE
#undef BARRY_CONSUMER_SYMBOLS
    return library;
}

#define barry_abi_version loaded_barry_abi_version
#define barry_options_contract_version loaded_barry_options_contract_version
#define barry_supported_symbologies loaded_barry_supported_symbologies
#define barry_scanner_new loaded_barry_scanner_new
#define barry_scanner_free loaded_barry_scanner_free
#define barry_scanner_execution_info loaded_barry_scanner_execution_info
#define barry_scan_gray loaded_barry_scan_gray
#define barry_find_regions_gray loaded_barry_find_regions_gray
#define barry_decode_regions_gray loaded_barry_decode_regions_gray
#define barry_barcode_data_bar loaded_barry_barcode_data_bar
#define barry_barcode_dotcode loaded_barry_barcode_dotcode
#define barry_barcode_ean_upc loaded_barry_barcode_ean_upc
#define barry_barcode_itf loaded_barry_barcode_itf
#define barry_barcode_han_xin loaded_barry_barcode_han_xin
#endif

/** Parse one operation and execution allocation before scanner construction. */
static int parse_options(int argc,ArgChar *const *argv,Options *options,char *error) {
    *options=(Options){.mode=SCAN};int mode_seen=0;
    for(int i=0;i<argc;i++) {
        const ArgChar *arg=argv[i];
        if(!argcmp(arg,ARG("--ready"))) {
            if(options->ready)return fail(error,"--ready may be specified once");
            options->ready=1;
        } else if(!argcmp(arg,ARG("--participants"))) {
            if(++i>=argc || !argv[i][0])return fail(error,"missing participants");
            ArgChar *end;errno=0;unsigned long value=argtoul(argv[i],&end,10);
            if(errno || *end || argv[i][0]=='-' || value>UINT32_MAX)return fail(error,"invalid participants");
            options->participants=(uint32_t)value;
        } else if(!argcmp(arg,ARG("--localize")) || !argcmp(arg,ARG("--decode-regions"))) {
            if(mode_seen)return fail(error,"specify one consumer operation");
            options->mode=!argcmp(arg,ARG("--localize"))?LOCALIZE:SUPPLIED;mode_seen=1;
        } else if(!argcmp(arg,ARG("--self-test")) || !argcmp(arg,ARG("--self-test-localization"))
                  || !argcmp(arg,ARG("--self-test-decode-regions"))) {
            if(argc!=1)return fail(error,"self-test options cannot be combined");
            options->test=!argcmp(arg,ARG("--self-test"))?1:!argcmp(arg,ARG("--self-test-localization"))?2:3;
        } else return fail(error,"unknown consumer mode");
    }
    return 1;
}
/** Probe all layout/option/format contracts before allocating reusable ownership. */
static int initialize(Consumer *c,uint32_t participants,char *error) {
    memset(c,0,sizeof(*c));
    if(barry_abi_version()!=CONSUMER_ABI_VERSION || barry_options_contract_version()!=OPTIONS_CONTRACT_VERSION
       || barry_supported_symbologies()!=NATIVE_MASK)
        return fail(error,"Barry ABI16/options6/all13 required; rebuild with .venv/bin/python tools/build.py --target rust and rebuild consumer");
    c->scanner=barry_scanner_new(participants);
    c->selection=barry_symbology_selection_default();
    return c->scanner!=NULL ? 1 : fail(error,"barry_scanner_new failed");
}
/** Release the owner before acknowledging EOF; failed ownership cannot claim close. */
static int close_consumer(Consumer *c,FILE *output,int acknowledge,int status) {
    if(c->scanner==NULL)status=1; /* A fatal native handle cannot acknowledge closure. */
    barry_scanner_free(c->scanner);c->scanner=NULL;
    if(status==0 && acknowledge
       && (fputs("{\"closed\":true}\n",output)==EOF || fflush(output)!=0))status=1;
    return status;
}
/** Parse decimal-only unsigned fields without accepting signs or overflow. */
static int unsigned_number(const char *text,uintmax_t maximum,uintmax_t *value) {
    if(!*text)return 0;
    for(const char *p=text;*p;p++)if(*p<'0'||*p>'9')return 0;
    errno=0;char *end;uintmax_t n=strtoumax(text,&end,10);
    if(errno || *end || n>maximum)return 0;
    *value=n;return 1;
}

/** The sole negative wire value is the unbounded maximum (-1). */
static int digit_bound(const char *text,int allow_unbounded,int32_t *value) {
    if(allow_unbounded && !strcmp(text,"-1")){*value=-1;return 1;}
    uintmax_t n;
    if(!unsigned_number(text,INT32_MAX,&n))return 0;
    *value=(int32_t)n;return 1;
}
/** Read an independently allocated binary buffer; the extra NUL serves JSON parsing, not image extent.
 * Every failure closes the file and releases any intermediate allocation. */
static int read_file(const char *path,uint8_t **data,size_t *length,char *error) {
#ifdef _WIN32
    int count=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,NULL,0);
    if(!count)return fail(error,"invalid UTF-8 input path");
    wchar_t *wide=malloc((size_t)count*sizeof(*wide));
    if(!wide)return fail(error,"cannot allocate input path");
    if(!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,wide,count)) {
        free(wide);return fail(error,"invalid UTF-8 input path");
    }
    if(!valid_path(wide)){free(wide);return fail(error,"path must be absolute without control characters");}
    FILE *f=_wfopen(wide,L"rb");free(wide);
#else
    if(!valid_path(path))return fail(error,"path must be absolute without control characters");
    FILE *f=fopen(path,"rb");
#endif
    if(!f)return fail(error,"cannot open input file");
    size_t cap=4096,used=0;uint8_t *p=malloc(cap+1);
    if(!p){fclose(f);return fail(error,"cannot allocate input");}
    for(;;) {
        used+=fread(p+used,1,cap-used,f);
        if(ferror(f)){free(p);fclose(f);return fail(error,"cannot read input file");}
        if(feof(f))break;
        if(used==cap){
            if(cap>(SIZE_MAX-1)/2){free(p);fclose(f);return fail(error,"input too large");}
            cap*=2;uint8_t *next=realloc(p,cap+1);
            if(!next){free(p);fclose(f);return fail(error,"cannot grow input");}p=next;
        }
    }
    if(fclose(f)!=0){free(p);return fail(error,"cannot close input file");}
    p[used]=0;*data=p;*length=used;return 1;
}
/** Reject nonfinite, degenerate or nonconvex supplied geometry in pixel coordinates. */
static int valid_quad(const double *q) {
    int positive=1,negative=1;
    for(size_t i=0;i<8;i++)if(!isfinite(q[i]))return 0;
    for(size_t i=0;i<4;i++) {
        size_t a=2*i,b=2*((i+1)%4),d=2*((i+2)%4);
        double cross=(q[b]-q[a])*(q[d+1]-q[b+1])-(q[b+1]-q[a+1])*(q[d]-q[b]);
        positive &= cross>0;negative &= cross<0;
    }
    double area=((q[2]-q[0])*(q[5]-q[1])-(q[3]-q[1])*(q[4]-q[0])
        +(q[4]-q[0])*(q[7]-q[1])-(q[5]-q[1])*(q[6]-q[0]))/2;
    return fabs(area)>1e-9 && (positive || negative);
}
typedef struct {const char *text;size_t at,length;} QuadJson;
static void ws(QuadJson *j){while(j->at<j->length && strchr(" \t\r\n",j->text[j->at])!=NULL && j->text[j->at]!=0)j->at++;}
static int take(QuadJson *j,char c){ws(j);if(j->at<j->length && j->text[j->at]==c){j->at++;return 1;}return 0;}
static int digit(QuadJson *j){return j->at<j->length && j->text[j->at]>='0' && j->text[j->at]<='9';}
/** Consume JSON number syntax before strtod, rejecting nonfinite coordinates. */
static int number(QuadJson *j,double *out) {
    ws(j);size_t first=j->at;
    if(j->at<j->length && j->text[j->at]=='-')j->at++;
    if(j->at<j->length && j->text[j->at]=='0')j->at++;
    else {size_t start=j->at;while(digit(j))j->at++;if(j->at==start)return 0;}
    if(j->at<j->length && j->text[j->at]=='.'){j->at++;size_t start=j->at;while(digit(j))j->at++;if(j->at==start)return 0;}
    if(j->at<j->length && (j->text[j->at]=='e'||j->text[j->at]=='E')) {
        j->at++;if(j->at<j->length && (j->text[j->at]=='+'||j->text[j->at]=='-'))j->at++;
        size_t start=j->at;while(digit(j))j->at++;if(j->at==start)return 0;
    }
    char *end;*out=strtod(j->text+first,&end);
    return end==j->text+j->at && isfinite(*out);
}
/** Parse only a bounded array of eight-coordinate quads; reject trailing content. */
static int parse_quads(const uint8_t *data,size_t length,BarryRegion *regions,size_t *count) {
    QuadJson j={(const char *)data,0,length};*count=0;
    if(!take(&j,'['))return 0;
    if(!take(&j,']'))for(;;) {
        if(*count==128 || !take(&j,'['))return 0;
        BarryRegion *r=&regions[*count];memset(r,0,sizeof(*r));
        for(size_t i=0;i<8;i++)if((i && !take(&j,',')) || !number(&j,&r->corners[i]))return 0;
        if(!take(&j,']') || !valid_quad(r->corners))return 0;
        (*count)++;
        if(take(&j,']'))break;
        if(!take(&j,','))return 0;
    }
    ws(&j);return j.at==j.length;
}
/** Validate counted UTF-8, including overlong, surrogate and truncation rejection. */
static int valid_utf8(const char *text,size_t n) {
    for(size_t i=0;i<n;) {
        unsigned char first=(unsigned char)text[i++];
        if(first<128)continue;
        size_t count;uint32_t value,minimum;
        if(first>=0xc2 && first<=0xdf){count=1;value=first&31;minimum=0x80;}
        else if(first>=0xe0 && first<=0xef){count=2;value=first&15;minimum=0x800;}
        else if(first>=0xf0 && first<=0xf4){count=3;value=first&7;minimum=0x10000;}
        else return 0;
        if(count>n-i)return 0;
        while(count--) {
            unsigned char next=(unsigned char)text[i++];
            if(next<0x80 || next>0xbf)return 0;
            value=(value<<6)|(next&63);
        }
        if(value<minimum || value>0x10ffff || (value>=0xd800 && value<=0xdfff))return 0;
    }
    return 1;
}
/** Check binary length/tail and format-specific ECC200 evidence before serialization.
 * Empty text is not treated as evidence that the binary payload is empty. */
static int valid_dm(const BarryBarcode *b) {
    const BarryDataMatrixInfo *d=&b->dm_info;
    if(b->dm_payload_length>4096)return 0;
    for(size_t i=b->dm_payload_length;i<4096;i++)if(b->dm_payload[i])return 0;
    if(b->symbology!=BARRY_DATA_MATRIX)
        return !b->dm_payload_length && !d->has_text && !d->rows && !d->columns && d->eci==-1
            && !d->gs1 && !d->corrected_codewords && !d->macro && d->sequence_index==-1
            && !d->sequence_count && d->sequence_file_id==-1 && !d->reader_programming
            && !d->fnc1_position && d->application_indicator==-1;
    static const int squares[]={10,12,14,16,18,20,22,24,26,32,36,40,44,48,52,64,72,80,88,96,104,120,132,144};
    int size=0;
    for(size_t i=0;i<sizeof(squares)/sizeof(*squares);i++)size|=d->rows==squares[i] && d->columns==squares[i];
    size|=(d->rows==8 && (d->columns==18 || d->columns==32))
        || (d->rows==12 && (d->columns==26 || d->columns==36))
        || (d->rows==16 && (d->columns==36 || d->columns==48));
    return size && (d->has_text==0 || d->has_text==1) && (d->has_text || !b->text_length)
        && d->eci>=-1 && d->eci<=999999 && (d->gs1==0 || d->gs1==1)
        && d->corrected_codewords>=0 && d->corrected_codewords<=2178
        && (d->macro==0 || d->macro==5 || d->macro==6)
        && (d->reader_programming==0 || d->reader_programming==1)
        && d->fnc1_position>=0 && d->fnc1_position<=2 && d->gs1==(d->fnc1_position==1)
        && (d->fnc1_position==2 ? ((d->application_indicator>=66 && d->application_indicator<=91)
            || (d->application_indicator>=98 && d->application_indicator<=123)
            || (d->application_indicator>=130 && d->application_indicator<=229)) : d->application_indicator==-1)
        && ((d->sequence_count==0 && d->sequence_index==-1 && d->sequence_file_id==-1)
            || (d->sequence_count>=2 && d->sequence_count<=16 && d->sequence_index>=0
                && d->sequence_index<d->sequence_count && d->sequence_file_id>=1 && d->sequence_file_id<=64516));
}
/** Emit authoritative Data Matrix bytes alongside optional text metadata. */
static void json_dm_info(const BarryBarcode *b) {
    fputs(",\"data_matrix_info\":",stdout);
    if(b->symbology!=BARRY_DATA_MATRIX){fputs("null",stdout);return;}
    const BarryDataMatrixInfo *d=&b->dm_info;
    fputs("{\"payload_bytes\":[",stdout);
    for(size_t i=0;i<b->dm_payload_length;i++)printf(i?",%u":"%u",(unsigned)b->dm_payload[i]);
    printf("],\"has_text\":%s,\"rows\":%"PRId32",\"columns\":%"PRId32",\"eci\":%"PRId32
        ",\"gs1\":%s,\"corrected_codewords\":%"PRId32",\"macro\":%"PRId32
        ",\"sequence_index\":%"PRId32",\"sequence_count\":%"PRId32",\"sequence_file_id\":%"PRId32
        ",\"reader_programming\":%s,\"fnc1_position\":%"PRId32",\"application_indicator\":%"PRId32"}",
        d->has_text?"true":"false",d->rows,d->columns,d->eci,d->gs1?"true":"false",d->corrected_codewords,
        d->macro,d->sequence_index,d->sequence_count,d->sequence_file_id,d->reader_programming?"true":"false",
        d->fnc1_position,d->application_indicator);
}
/** Validate PDF counted arrays, correction layout, ECI and Macro transport evidence. */
static int valid_pdf417(const BarryBarcode *b) {
    const BarryPdf417Info *p=&b->pdf417_info;
    if(p->payload_length>4096 || p->eci_control_count>928 || p->macro_file_id_length>2784
        || p->macro_optional_count>928)return 0;
    for(size_t i=p->payload_length;i<4096;i++)if(p->payload[i])return 0;
    for(size_t i=p->eci_control_count;i<928;i++)
        if(p->eci_controls[i].offset || p->eci_controls[i].control || p->eci_controls[i].assignment)return 0;
    for(size_t i=p->macro_file_id_length;i<2785;i++)if(p->macro_file_id[i])return 0;
    for(size_t i=p->macro_optional_count;i<928;i++)if(p->macro_optional_fields[i])return 0;
    if(b->symbology!=BARRY_PDF417)
        return !p->has_text && !p->variant && !p->rows && !p->columns && p->error_correction_level==-1
            && !p->error_correction_codewords && !p->corrected_codewords && p->eci==-1
            && !p->reader_initialization && !p->payload_length && !p->eci_control_count
            && p->macro_segment_index==-1 && !p->macro_last_segment
            && !p->macro_file_id_length && !p->macro_optional_count;
    if((p->has_text!=0 && p->has_text!=1) || (!p->has_text && b->text_length)
        || (p->reader_initialization!=0 && p->reader_initialization!=1)
        || p->corrected_codewords<0 || p->corrected_codewords>p->error_correction_codewords)return 0;
    if(p->variant==3) {
        /* ISO catalogued layouts, matching the unchanged native decoder table. */
        static const int layouts[][3]={
            {11,1,7},{14,1,7},{17,1,7},{20,1,8},{24,1,8},{28,1,8},
            {8,2,8},{11,2,9},{14,2,9},{17,2,10},{20,2,11},{23,2,13},{26,2,15},
            {6,3,12},{8,3,14},{10,3,16},{12,3,18},{15,3,21},{20,3,26},{26,3,32},
            {32,3,38},{38,3,44},{44,3,50},{4,4,8},{6,4,12},{8,4,14},{10,4,16},
            {12,4,18},{15,4,21},{20,4,26},{26,4,32},{32,4,38},{38,4,44},{44,4,50}};
        int layout=0;
        for(size_t i=0;i<sizeof(layouts)/sizeof(*layouts);i++)
            layout|=p->rows==layouts[i][0] && p->columns==layouts[i][1]
                && p->error_correction_codewords==layouts[i][2];
        if(p->error_correction_level!=-1 || !layout)return 0;
    } else {
        if((p->variant!=1 && p->variant!=2) || p->rows<3 || p->rows>90
            || p->columns<1 || p->columns>30 || p->error_correction_level<0 || p->error_correction_level>8)return 0;
        int total=p->rows*p->columns;
        if(total>928 || p->error_correction_codewords!=(2<<p->error_correction_level)
            || p->error_correction_codewords+1>=total)return 0;
    }
    uint32_t offset=0;int32_t charset=-1;
    for(size_t i=0;i<p->eci_control_count;i++) {
        const BarryPdf417ECI *e=&p->eci_controls[i];
        if(e->offset<offset || e->offset>p->payload_length)return 0;
        offset=e->offset;
        if(e->control==927) {
            if(e->assignment>=900)return 0;
            charset=(int32_t)e->assignment;
        } else if(e->control==926) {
            if(e->assignment<900 || e->assignment>=810900)return 0;
        } else if(e->control==925) {
            if(e->assignment<810900 || e->assignment>=811800)return 0;
        } else return 0;
        if(p->has_text && (e->control!=927 || (e->assignment!=3 && e->assignment!=26)))return 0;
    }
    if(p->eci!=charset)return 0;
    if(p->macro_segment_index==-1)
        return !p->macro_last_segment && !p->macro_file_id_length && !p->macro_optional_count;
    if(p->macro_segment_index<0 || p->macro_segment_index>99998
        || (p->macro_last_segment!=0 && p->macro_last_segment!=1)
        || !p->macro_file_id_length || p->macro_file_id_length%3)return 0;
    for(size_t i=0;i<p->macro_file_id_length;i++) {
        char value=p->macro_file_id[i];
        if(value<'0' || value>'9' || (i%3==0 && value>'8'))return 0;
    }
    for(size_t i=0;i<p->macro_optional_count;i++)if(p->macro_optional_fields[i]>928)return 0;
    return 1;
}
/** Emit counted PDF byte arrays and controls without interpreting Macro segments. */
static void json_pdf417_info(const BarryBarcode *b) {
    fputs(",\"pdf417_info\":",stdout);
    if(b->symbology!=BARRY_PDF417){fputs("null",stdout);return;}
    const BarryPdf417Info *p=&b->pdf417_info;
    fputs("{\"payload_bytes\":[",stdout);
    for(size_t i=0;i<p->payload_length;i++)printf(i?",%u":"%u",(unsigned)p->payload[i]);
    printf("],\"has_text\":%s,\"variant\":\"%s\",\"rows\":%"PRId32",\"columns\":%"PRId32",\"error_correction_level\":",
        p->has_text?"true":"false",p->variant==1?"full":p->variant==2?"compact":"micro",p->rows,p->columns);
    if(p->error_correction_level<0)fputs("null",stdout);else printf("%"PRId32,p->error_correction_level);
    printf(",\"error_correction_codewords\":%"PRId32",\"corrected_codewords\":%"PRId32",\"eci\":",
        p->error_correction_codewords,p->corrected_codewords);
    if(p->eci<0)fputs("null",stdout);else printf("%"PRId32,p->eci);
    fputs(",\"eci_controls\":[",stdout);
    for(size_t i=0;i<p->eci_control_count;i++) {
        const BarryPdf417ECI *e=&p->eci_controls[i];
        printf("%s[%"PRIu32",%"PRIu32",%"PRIu32"]",
            i?",":"",e->offset,e->control,e->assignment);
    }
    printf("],\"reader_initialization\":%s,\"macro_info\":",p->reader_initialization?"true":"false");
    if(p->macro_segment_index<0)fputs("null",stdout);
    else {
        printf("{\"segment_index\":%"PRId32",\"file_id\":",p->macro_segment_index);
        json_text(p->macro_file_id,p->macro_file_id_length);
        printf(",\"last_segment\":%s,\"optional_fields\":[",p->macro_last_segment?"true":"false");
        for(size_t i=0;i<p->macro_optional_count;i++)printf(i?",%u":"%u",(unsigned)p->macro_optional_fields[i]);
        fputs("]}",stdout);
    }
    putchar('}');
}
/** The format tag selects the sole active union member. */
static int valid_aztec(const BarryBarcode *b) {
    const BarryAztecInfo *a=&b->aztec_info;
    if(a->has_text>1 || (!a->has_text && b->text_length) || a->compact>1
        || a->gs1>1 || a->reader_initialization>1 || a->eci_count>1664
        || a->payload_length>sizeof(a->payload)
        || a->sequence_id_length>sizeof(a->payload)-a->payload_length)return 0;
    if(a->layers<1 || a->layers>(a->compact?4u:32u))return 0;
    uint32_t width=a->layers<=2?6:a->layers<=8?8:a->layers<=22?10:12;
    uint32_t words=((a->compact?88:112)+16*a->layers)*a->layers/width;
    if(a->data_codewords<1 || a->data_codewords>words-3 || a->data_codewords>(a->compact?64u:2048u)
        || a->corrected_codewords>words-a->data_codewords
        || a->mode_corrected_codewords>(a->compact?5u:6u))return 0;
    if(a->reader_initialization) {
        uint32_t flag=a->compact?32:1024;
        if((a->compact?a->layers!=1:a->layers>22) || a->data_codewords>flag
            || a->data_codewords+flag<=words)return 0;
    }
    if(a->sequence_count==0) {
        if(a->sequence_index!=-1 || a->sequence_id_length)return 0;
    } else if(a->sequence_count<2 || a->sequence_count>26 || a->sequence_index<0
        || (uint32_t)a->sequence_index>=a->sequence_count)return 0;
    for(size_t i=(size_t)a->payload_length+a->sequence_id_length;i<sizeof(a->payload);i++)
        if(a->payload[i])return 0;
    uint32_t previous=0;
    for(size_t i=0;i<a->eci_count;i++) {
        uint32_t offset=a->eci_controls[i].offset, assignment=a->eci_controls[i].assignment;
        if(offset<previous || offset>a->payload_length || assignment>999999
            || (a->has_text && assignment!=3 && assignment!=26))return 0;
        previous=offset;
    }
    for(size_t i=a->eci_count;i<1664;i++)
        if(a->eci_controls[i].offset || a->eci_controls[i].assignment)return 0;
    return 1;
}
/** Serialize the two counted byte arrays without losing embedded NUL. */
static void json_aztec_info(const BarryBarcode *b) {
    fputs(",\"aztec_info\":",stdout);
    if(b->symbology!=BARRY_AZTEC){fputs("null",stdout);return;}
    const BarryAztecInfo *a=&b->aztec_info;
    fputs("{\"payload_bytes\":[",stdout);
    for(size_t i=0;i<a->payload_length;i++)printf(i?",%u":"%u",(unsigned)a->payload[i]);
    printf("],\"has_text\":%s,\"compact\":%s,\"layers\":%"PRIu32",\"data_codewords\":%"PRIu32
        ",\"corrected_codewords\":%"PRIu32",\"mode_corrected_codewords\":%"PRIu32",\"eci_controls\":[",
        a->has_text?"true":"false",a->compact?"true":"false",a->layers,a->data_codewords,
        a->corrected_codewords,a->mode_corrected_codewords);
    for(size_t i=0;i<a->eci_count;i++)printf("%s[%"PRIu32",%"PRIu32"]",
        i?",":"",a->eci_controls[i].offset,a->eci_controls[i].assignment);
    printf("],\"gs1\":%s,\"reader_initialization\":%s,\"sequence_index\":%"PRId32
        ",\"sequence_count\":%"PRIu32",\"sequence_id_bytes\":[",
        a->gs1?"true":"false",a->reader_initialization?"true":"false",a->sequence_index,a->sequence_count);
    for(size_t i=0;i<a->sequence_id_length;i++)printf(i?",%u":"%u",(unsigned)a->payload[a->payload_length+i]);
    fputs("]}",stdout);
}

static int valid_maxicode(const BarryBarcode *b) {
    const BarryMaxiCodeInfo *m=barry_barcode_maxicode(b);
    if(!m)return 0;
    for(size_t i=m->payload_length;i<sizeof(m->payload);i++)if(m->payload[i])return 0;
    for(size_t i=m->postal_code_length;i<sizeof(m->postal_code);i++)if(m->postal_code[i])return 0;
    if(m->mode>3)
        for(size_t i=0;i<3;i++)if(m->country_code[i] || m->service_class[i])return 0;
    for(size_t i=m->eci_count;i<144;i++)
        if(m->eci_controls[i].offset || m->eci_controls[i].assignment)return 0;
    return 1;
}

static void json_maxicode_info(const BarryBarcode *b) {
    fputs(",\"maxicode_info\":",stdout);
    if(b->symbology!=BARRY_MAXICODE){fputs("null",stdout);return;}
    /* Result collector validated this active arm before starting serialization. */
    const BarryMaxiCodeInfo *m=&b->maxicode_info;
    fputs("{\"payload_bytes\":[",stdout);
    for(size_t i=0;i<m->payload_length;i++)printf(i?",%u":"%u",(unsigned)m->payload[i]);
    printf("],\"has_text\":%s,\"mode\":%"PRIu32",\"postal_code\":",m->has_text?"true":"false",m->mode);
    if(m->mode<=3) {
        json_text((const char *)m->postal_code,m->postal_code_length);
        fputs(",\"country_code\":",stdout);json_text((const char *)m->country_code,3);
        fputs(",\"service_class\":",stdout);json_text((const char *)m->service_class,3);
    } else fputs("null,\"country_code\":null,\"service_class\":null",stdout);
    printf(",\"primary_corrected_codewords\":%"PRIu32",\"secondary_corrected_codewords\":%"PRIu32
        ",\"sequence_index\":%"PRId32",\"sequence_count\":%"PRIu32",\"eci_controls\":[",
        m->primary_corrected_codewords,m->secondary_corrected_codewords,m->sequence_index,m->sequence_count);
    for(size_t i=0;i<m->eci_count;i++)
        printf("%s[%"PRIu32",%"PRIu32"]",i?",":"",m->eci_controls[i].offset,m->eci_controls[i].assignment);
    fputs("]}",stdout);
}

static void json_data_bar_info(const BarryBarcode *b) {
    static const char *const layouts[]={NULL,"OMNIDIRECTIONAL_OR_TRUNCATED","STACKED","STACKED_OMNIDIRECTIONAL",
        "LIMITED","EXPANDED","EXPANDED_STACKED","STACKED_UNSPECIFIED"};
    static const char *const linkages[]={"STANDALONE","LINKED_UNREAD","CC_A","CC_B"};
    fputs(",\"data_bar_info\":",stdout);
    if(b->symbology!=BARRY_GS1_DATABAR){fputs("null",stdout);return;}
    /* The checked accessor validated the active arm, text and packed spans. */
    const BarryDataBarInfo *d=&b->data_bar_info;
    printf("{\"layout\":\"%s\",\"data_rows\":%u,\"linkage\":\"%s\",\"primary_length\":%u,\"secondary_offset\":",
        layouts[d->layout],(unsigned)d->data_rows,linkages[d->linkage],(unsigned)d->primary_length);
    if(d->secondary_offset)printf("%u",(unsigned)d->secondary_offset);else fputs("null",stdout);
    fputs(",\"extra_packets\":[",stdout);
    for(size_t i=0;i<d->packet_count;i++) {
        const BarryDataBarPacketSpan *packet=&d->packets[i];
        printf("%s{\"identifier\":\"%s\",\"bytes\":[",i?",":"",
            packet->identifier==BARRY_DATABAR_PACKET_E1?"]e1":"]e2");
        for(size_t j=0;j<packet->length;j++)printf(j?",%u":"%u",(unsigned)d->packet_bytes[packet->offset+j]);
        fputs("]}",stdout);
    }
    fputs("]}",stdout);
}

static void json_dotcode_info(const BarryBarcode *b) {
    fputs(",\"dotcode_info\":",stdout);
    if(b->symbology!=BARRY_DOTCODE){fputs("null",stdout);return;}
    /* The collector checked this active arm, including projection and tails. */
    const BarryDotCodeInfo *d=&b->dotcode_info;
    fputs("{\"payload_bytes\":[",stdout);
    for(size_t i=0;i<d->payload_length;i++)printf(i?",%u":"%u",(unsigned)d->payload[i]);
    printf("],\"has_text\":%s,\"rows\":%"PRIu32",\"columns\":%"PRIu32",\"mask\":%"PRIu32
        ",\"corrected_codewords\":%"PRIu32",\"gs1\":%s,\"reader_programming\":%s,\"macro_format\":",
        d->has_text?"true":"false",d->rows,d->columns,d->mask,d->corrected_codewords,
        d->gs1?"true":"false",d->reader_programming?"true":"false");
    if(d->macro_format[0])json_text((const char *)d->macro_format,2);else fputs("null",stdout);
    fputs(",\"sequence_index\":",stdout);
    if(d->sequence_index)printf("%"PRIu32,d->sequence_index);else fputs("null",stdout);
    fputs(",\"sequence_count\":",stdout);
    if(d->sequence_count)printf("%"PRIu32,d->sequence_count);else fputs("null",stdout);
    fputs(",\"eci_controls\":[",stdout);
    for(size_t i=0;i<d->eci_count;i++)
        printf("%s[%"PRIu32",%"PRIu32"]",i?",":"",d->eci_controls[i].offset,d->eci_controls[i].assignment);
    fputs("]}",stdout);
}
static void json_ean_upc_info(const BarryBarcode *b) {
    const BarryEanUpcInfo *info=barry_barcode_ean_upc(b);
    fputs(",\"ean_upc_info\":",stdout);
    if(!info){fputs("null",stdout);return;}
    fputs("{\"subtype\":",stdout);
    json_string(ean_upc_subtypes[info->subtype]);
    fputs(",\"supplement\":",stdout);
    if(info->supplement_length)
        json_text(b->text+b->text_length-info->supplement_length,info->supplement_length);
    else fputs("null",stdout);
    putchar('}');
}

static void json_itf_info(const BarryBarcode *b) {
    fputs(",\"itf_info\":",stdout);
    if(b->symbology!=BARRY_ITF){fputs("null",stdout);return;}
    fputs("{\"subtype\":",stdout);
    json_string(itf_subtypes[b->itf_info.subtype]);
    putchar('}');
}

static void json_han_xin_info(const BarryBarcode *b) {
    fputs(",\"han_xin_info\":",stdout);
    if(b->symbology!=BARRY_HAN_XIN){fputs("null",stdout);return;}
    const BarryHanXinInfo *h=&b->han_xin_info; /* Already validated by the collector. */
    fputs("{\"payload_bytes\":[",stdout);
    for(size_t i=0;i<h->payload_length;i++)printf(i?",%u":"%u",(unsigned)h->payload[i]);
    printf("],\"has_text\":%s,\"version\":%"PRIu32",\"level\":%"PRIu32",\"mask\":%"PRIu32
        ",\"corrected_codewords\":%"PRIu32",\"gs1\":%s,\"eci_controls\":[",
        h->has_text?"true":"false",h->version,h->level,h->mask,h->corrected_codewords,h->gs1?"true":"false");
    for(size_t i=0;i<h->eci_count;i++)
        printf("%s[%u,%"PRIu32"]",i?",":"",
            (unsigned)h->eci_controls[i].offset,h->eci_controls[i].assignment);
    fputs("]}",stdout);
}

/** Validate format-specific QR controls independently of the selected subtype mask. */
static int valid_qr(const BarryQRInfo *q) {
    if(q->version<1 || q->level<0 || q->level>4 || q->mask<0 || q->mask>7
        || q->corrected_codewords<0 || q->corrected_codewords>3706 || q->fnc1<0 || q->fnc1>2)return 0;
    const int append_absent=q->sequence_count==0 && q->sequence_index==-1 && q->sequence_parity==-1;
    if(!append_absent && !(q->sequence_count>=1 && q->sequence_count<=16 && q->sequence_index>=0
        && q->sequence_index<q->sequence_count && q->sequence_parity>=0 && q->sequence_parity<=255))return 0;
    if(q->fnc1==2 ? !((q->application_indicator>=0 && q->application_indicator<=99)
                   || (q->application_indicator>=165 && q->application_indicator<=190)
                   || (q->application_indicator>=197 && q->application_indicator<=222))
                  : q->application_indicator!=-1)return 0;
    switch(q->subtype) {
    case BARRY_QR_MODEL_1:
        return q->version<=14 && q->level<=3 && q->corrected_codewords<=396 && q->fnc1==0;
    case BARRY_QR_MODEL_2:
        return q->version<=40 && q->level<=3;
    case BARRY_QR_MICRO_QR: {
        static const int parity[4][5]={{-1,-1,-1,-1,0},{5,6,-1,-1,-1},
                                       {6,8,-1,-1,-1},{8,10,14,-1,-1}};
        return q->version<=4 && q->mask<=3 && q->fnc1==0 && append_absent
            && q->corrected_codewords<=parity[q->version-1][q->level];
    }
    default:return 0;
    }
}

/** Reject inconsistent evidence, including nonformat metadata leaking from reuse. */
static int valid_evidence(const BarryBarcode *b) {
    const BarryQRInfo *q=&b->qr_info;
    if(!isfinite(b->fit_error) || b->fit_error<0 || !valid_dm(b)
        || !(b->symbology==BARRY_DOTCODE?barry_barcode_dotcode(b)!=NULL:
             b->symbology==BARRY_GS1_DATABAR?barry_barcode_data_bar(b)!=NULL:
             b->symbology==BARRY_EAN_UPC?barry_barcode_ean_upc(b)!=NULL:
             b->symbology==BARRY_ITF?barry_barcode_itf(b)!=NULL:
             b->symbology==BARRY_HAN_XIN?barry_barcode_han_xin(b)!=NULL:
             b->symbology==BARRY_MAXICODE?valid_maxicode(b):
             b->symbology==BARRY_AZTEC?valid_aztec(b):valid_pdf417(b)))return 0;
    if(b->symbology!=BARRY_QR_CODE)
        return (b->symbology==BARRY_DATA_MATRIX || b->symbology==BARRY_PDF417
                || b->symbology==BARRY_AZTEC || b->symbology==BARRY_MAXICODE
                || b->symbology==BARRY_DOTCODE || b->symbology==BARRY_HAN_XIN
                ? b->votes==1 && b->scanlines==0 : b->votes>=2 && b->votes<=b->scanlines && b->scanlines<=21)
            && q->version==0 && q->level==-1 && q->mask==-1 && q->corrected_codewords==0
            && q->fnc1==0 && q->application_indicator==-1 && q->sequence_index==-1
            && q->sequence_count==0 && q->sequence_parity==-1 && q->subtype==0;
    return b->votes==1 && b->scanlines==0 && valid_qr(q);
}
/** Emit nullable QR evidence rather than fabricating metadata for other formats. */
static void json_qr_info(const BarryBarcode *b) {
    fputs(",\"qr_info\":",stdout);
    if(b->symbology!=BARRY_QR_CODE){fputs("null",stdout);return;}
    const BarryQRInfo *q=&b->qr_info;
    printf("{\"version\":%"PRId32",\"error_correction\":\"%s\",\"mask\":%"PRId32
        ",\"corrected_codewords\":%"PRId32",\"fnc1\":%"PRId32",\"application_indicator\":%"PRId32
        ",\"sequence_index\":%"PRId32",\"sequence_count\":%"PRId32",\"sequence_parity\":%"PRId32",\"subtype\":\"%s\"}",
        q->version,qr_levels[q->level],q->mask,q->corrected_codewords,q->fnc1,q->application_indicator,
        q->sequence_index,q->sequence_count,q->sequence_parity,qr_subtypes[q->subtype]);
}
/** Check counted text; typed checksum and subtype rules are checked with evidence. */
static int valid_text(uint32_t kind,const char *text,size_t n) {
    if(kind>=sizeof(symbologies)/sizeof(*symbologies) || !symbologies[kind]
        || n>(kind==BARRY_HAN_XIN?13056u:8192u))return 0;
    if(kind==BARRY_EAN_UPC) {
        if(n!=8 && n!=10 && n!=12 && n!=13 && n!=14 && n!=15 && n!=17 && n!=18)return 0;
        for(size_t k=0;k<n;k++)if(text[k]<'0' || text[k]>'9')return 0;
        return 1;
    }
    if(kind==BARRY_GS1_DATABAR) {
        if(n==0 || n>512)return 0;
        for(size_t k=0;k<n;k++)
            if(text[k]!=0x1d && ((unsigned char)text[k]<32 || (unsigned char)text[k]>126))return 0;
        return 1;
    }
    if(kind==BARRY_ITF)return n>=1 && n<=128; /* The checked arm validates the digits. */
    if(kind>=BARRY_QR_CODE)return valid_utf8(text,n);
    if(n==0 || n>256)return 0;
    if(kind==BARRY_CODE_128) {
        /* Latin-1 codepoints in shortest-form UTF-8; NUL is counted data. */
        for(size_t k=0;k<n;k++) {
            unsigned char first=(unsigned char)text[k];
            if(first<128)continue;
            if((first!=0xc2 && first!=0xc3) || k+1>=n)return 0;
            unsigned char second=(unsigned char)text[++k];
            if(second<0x80 || second>0xbf)return 0;
        }
        return 1;
    }
    if(kind==BARRY_CODE_39) {
        if(n<1 || n>64)return 0;
        for(size_t k=0;k<n;k++)
            if(!text[k] || !strchr("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%",text[k]))return 0;
        return 1;
    }
    if(kind==BARRY_CODE_93) {
        if(n<1 || n>120)return 0;
        for(size_t k=0;k<n;k++)if((unsigned char)text[k]>127)return 0;
        return 1;
    }
    return 0;
}

/** Reject any result outside the submitted family and applicable nested selection. */
static int requested_barcode(const BarryBarcode *b,const BarrySymbologySelection *selection) {
    if(!(selection->enabled & (UINT32_C(1)<<(b->symbology-1))))return 0;
    if(b->symbology==BARRY_QR_CODE)
        return (selection->qr_subtypes & (UINT32_C(1)<<(b->qr_info.subtype-1)))!=0;
    if(b->symbology==BARRY_PDF417)
        return (selection->pdf417_subtypes & (b->pdf417_info.variant==3 ? 2u : 1u))!=0;
    if(b->symbology==BARRY_GS1_DATABAR) {
        /* Observed layout IDs are not the physical subtype IDs. */
        static const uint32_t compatible[]={0,3,4,8,16,32,64,12};
        return (selection->databar_subtypes & compatible[b->data_bar_info.layout])!=0
            && (selection->databar_read_linked_component ||
                (b->data_bar_info.linkage!=BARRY_DATABAR_CC_A && b->data_bar_info.linkage!=BARRY_DATABAR_CC_B));
    }
    if(b->symbology==BARRY_ITF) {
        return (selection->itf_subtypes & (UINT32_C(1)<<(b->itf_info.subtype-1)))
            && b->text_length>=(uint32_t)selection->itf_min_length
            && (selection->itf_max_length==-1 || b->text_length<=(uint32_t)selection->itf_max_length);
    }
    if(b->symbology==BARRY_EAN_UPC) {
        if(!(selection->ean_upc_subtypes & (UINT32_C(1)<<(b->ean_upc_info.subtype-1))))return 0;
        const uint8_t length=b->ean_upc_info.supplement_length;
        switch(selection->supplement_policy) {
        case BARRY_EAN_UPC_IGNORE:return length==0;
        case BARRY_EAN_UPC_READ_IF_FOUND:return 1;
        case BARRY_EAN_UPC_REQUIRE_2:return length==2;
        case BARRY_EAN_UPC_REQUIRE_5:return length==5;
        case BARRY_EAN_UPC_REQUIRE_2_OR_5:return length!=0;
        default:return 0;
        }
    }
    return 1;
}
/** Validate scalar completion/timing, geometry, text and evidence before JSON output. */
static int valid_result(const Consumer *c,Mode mode,size_t capacity,char *error) {
    if(c->count>capacity || c->complete>1 || c->stop>3 || c->complete!=(c->stop==0)
        || !isfinite(c->elapsed) || c->elapsed<0 || !isfinite(c->localization) || c->localization<0)
        return fail(error,"invalid result metadata");
    if(mode==SUPPLIED && c->localization!=0)return fail(error,"supplied decode performed localization");
    for(size_t i=0;i<c->count;i++) {
        const double *corners;
        if(mode==LOCALIZE)corners=c->regions[i].corners;
        else {
            const BarryBarcode *b=&c->barcodes[i];
            if((b->symbology!=BARRY_DOTCODE && b->symbology!=BARRY_HAN_XIN
                && !valid_text(b->symbology,b->text,b->text_length)) || !valid_evidence(b))
                return fail(error,"invalid barcode metadata or text");
            if(!requested_barcode(b,&c->selection))return fail(error,"barcode is outside the requested selection");
            if(b->symbology!=BARRY_DOTCODE && b->symbology!=BARRY_HAN_XIN)
                for(size_t k=b->text_length;k<sizeof(b->text);k++)
                    if(b->text[k]!=0)return fail(error,"invalid barcode padding");
            corners=b->corners;
        }
        for(size_t k=0;k<8;k++)if(!isfinite(corners[k]))return fail(error,"non-finite output corner");
    }
    return 1;
}
/** Perform exactly one synchronous call with disjoint fixed buffers.
 * A contained internal failure retires the poisoned owner immediately; capacity
 * failures are never retried by rescanning. Outer time includes this boundary. */
static int call(Consumer *c,Mode mode,const uint8_t *pixels,size_t length,uint32_t w,uint32_t h,size_t stride,
                uint64_t budget,uint32_t cap,size_t supplied,char *error) {
    double start=now();int32_t status;
    if(mode==LOCALIZE) {
        c->localization=0;
        status=barry_find_regions_gray(c->scanner,pixels,length,w,h,stride,budget,c->selection,0,cap,c->regions,cap,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->execution);
    } else if(mode==SUPPLIED) {
        status=barry_decode_regions_gray(c->scanner,pixels,length,w,h,stride,supplied?c->inputs:NULL,supplied,budget,c->selection,0,
            supplied?c->barcodes:NULL,supplied,&c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
    } else {
        status=barry_scan_gray(c->scanner,pixels,length,w,h,stride,budget,c->selection,0,cap,c->barcodes,cap,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
    }
    c->outer=(now()-start)*1000;
    if(status!=BARRY_OK) {
        if(status==BARRY_INTERNAL_ERROR){barry_scanner_free(c->scanner);c->scanner=NULL;return fail(error,"native internal error; restart consumer");}
        if(status==BARRY_INVALID_ARGUMENT)return fail(error,"native invalid argument");
        if(status==BARRY_UNSUPPORTED_SYMBOLOGY)return fail(error,"requested symbology is unsupported by this native owner");
        return fail(error,"unexpected native output capacity/status; no rescan performed");
    }
    return valid_result(c,mode,mode==SUPPLIED?supplied:cap,error);
}
/** Report actual caller-inclusive participation, not configured speedup. */
static void json_execution(const BarryExecutionInfo *e) {
    printf("{\"available_cpus\":%"PRIu32",\"participant_limit\":%"PRIu32",\"pool_helpers\":%"PRIu32",\"participants_used\":%"PRIu32",\"peak_participants\":%"PRIu32"}",e->available_cpus,e->participant_limit,e->pool_helpers,e->participants_used,e->peak_participants);
}
/** Serialize only validated independent records; elapsed quantities are milliseconds. */
static void json_result(const Consumer *c,Mode mode,uint64_t budget,uint32_t cap) {
    printf("{\"%s\":[",mode==LOCALIZE?"regions":"barcodes");
    for(size_t i=0;i<c->count;i++) {
        if(i)putchar(',');
        const double *q;
        if(mode==LOCALIZE) {
            const BarryRegion *r=&c->regions[i];q=r->corners;
            printf("{\"left\":%"PRIu32",\"top\":%"PRIu32",\"right\":%"PRIu32",\"bottom\":%"PRIu32,r->left,r->top,r->right,r->bottom);
        } else {
            const BarryBarcode *b=&c->barcodes[i];q=b->corners;
            fputs("{\"text\":",stdout);json_text(b->text,b->text_length);fputs(",\"symbology\":",stdout);json_string(symbologies[b->symbology]);
            printf(",\"left\":%"PRIu32",\"top\":%"PRIu32",\"right\":%"PRIu32",\"bottom\":%"PRIu32
                ",\"votes\":%"PRIu32",\"scanlines\":%"PRIu32",\"fit_error\":%.17g",b->left,b->top,b->right,b->bottom,b->votes,b->scanlines,b->fit_error);
            json_qr_info(b);
            json_dm_info(b);
            json_pdf417_info(b);
            json_aztec_info(b);
            json_maxicode_info(b);
            json_data_bar_info(b);
            json_dotcode_info(b);
            json_ean_upc_info(b);
            json_itf_info(b);
            json_han_xin_info(b);
        }
        fputs(",\"corners\":[",stdout);for(size_t k=0;k<8;k++)printf(k?",%.17g":"%.17g",q[k]);fputs("]}",stdout);
    }
    printf("],\"complete\":%s,\"stop_reason\":\"%s\",\"elapsed_ms\":%.17g,\"outer_elapsed_ms\":%.17g",
        c->complete?"true":"false",stops[c->stop],c->elapsed,c->outer);
    if(mode!=LOCALIZE)printf(",\"localization_ms\":%.17g",c->localization);
    fputs(",\"execution\":",stdout);json_execution(&c->execution);
    printf(",\"request_options\":{\"protocol_version\":%d,\"options_contract\":%d,\"budget_ms\":%"PRIu64
        ",\"enabled_mask\":%"PRIu32",\"ean_upc_subtypes\":%"PRIu32",\"supplement_policy\":%"PRIu32
        ",\"itf_subtypes\":%"PRIu32",\"itf_min_length\":%"PRId32",\"itf_max_length\":%"PRId32
        ",\"qr_subtypes\":%"PRIu32",\"pdf417_subtypes\":%"PRIu32",\"databar_subtypes\":%"PRIu32
        ",\"databar_read_linked_component\":%"PRIu32
        ",\"max_regions\":%"PRIu32"}",RAW_PROTOCOL_VERSION,OPTIONS_CONTRACT_VERSION,budget,
        c->selection.enabled,c->selection.ean_upc_subtypes,c->selection.supplement_policy,
        c->selection.itf_subtypes,c->selection.itf_min_length,c->selection.itf_max_length,
        c->selection.qr_subtypes,c->selection.pdf417_subtypes,c->selection.databar_subtypes,
        c->selection.databar_read_linked_component,cap);
    puts("}");fflush(stdout);
}
/** Validate request dimensions/stride overflow before allocating input buffers.
 * The native call checks minimum final-row extent: trailing row padding need not
 * exist. Free pixels only after synchronous readers have drained on return. */
static int request(Consumer *c,Mode mode,char *line,size_t length,char *error) {
    for(size_t i=0;i<length;i++)if(((unsigned char)line[i]<32 && line[i]!='\t') || (unsigned char)line[i]==127)return fail(error,"protocol control character");
    char *fields[17];size_t count=1;fields[0]=line;
    for(size_t i=0;i<length;i++)if(line[i]=='\t') {
        if(count==17)return fail(error,"incorrect protocol field count");
        line[i]=0;fields[count++]=line+i+1;
    }
    if(count!=(mode==SUPPLIED?17:16))return fail(error,"incorrect protocol field count");
    uintmax_t n[8],qr_subtypes,pdf417_subtypes,databar_subtypes,databar_read_linked_component,cap_field;
    for(size_t i=0;i<8;i++)if(!unsigned_number(fields[i],i==2?SIZE_MAX:i==3?UINT64_MAX:UINT32_MAX,&n[i]))return fail(error,"invalid unsigned field");
    if(!unsigned_number(fields[10],7,&qr_subtypes))return fail(error,"invalid QR subtype selection");
    if(!unsigned_number(fields[11],3,&pdf417_subtypes))return fail(error,"invalid PDF417 subtype selection");
    if(!unsigned_number(fields[12],127,&databar_subtypes))return fail(error,"invalid DataBar subtype selection");
    if(!unsigned_number(fields[13],1,&databar_read_linked_component))return fail(error,"invalid DataBar linked-component selection");
    if(!unsigned_number(fields[14],UINT32_MAX,&cap_field))return fail(error,"invalid unsigned field");
    int32_t itf_min,itf_max;
    if(!digit_bound(fields[8],0,&itf_min) || !digit_bound(fields[9],1,&itf_max)
        || (itf_max!=-1 && itf_max<itf_min))return fail(error,"invalid ITF digit bounds");
    if(n[0]<1 || n[0]>65535 || n[1]<1 || n[1]>65535 || n[0]*n[1]>100000000)return fail(error,"invalid image dimensions");
    if(n[2]<n[0] || n[2]>INTPTR_MAX || (n[1]-1)>(SIZE_MAX-n[0])/n[2])return fail(error,"invalid stride");
    if(cap_field>128 || (mode!=SUPPLIED && cap_field==0))return fail(error,"invalid options");
    if(n[4]&~(uintmax_t)NATIVE_MASK)return fail(error,"requested symbology is unsupported by this native owner");
    if(n[5]>0xf || n[6]>BARRY_EAN_UPC_REQUIRE_2_OR_5)return fail(error,"invalid EAN/UPC selection");
    if(n[7]>0x7)return fail(error,"invalid ITF subtype selection");
    size_t supplied=0;
    if(mode==SUPPLIED) {
        uint8_t *json;size_t len;
        if(!read_file(fields[16],&json,&len,error))return 0;
        int ok=parse_quads(json,len,c->inputs,&supplied);free(json);
        if(!ok)return fail(error,"invalid quadrilateral JSON/geometry");
        if(supplied!=cap_field)return fail(error,"region cap must equal supplied count");
    }
    uint8_t *pixels;size_t len;if(!read_file(fields[15],&pixels,&len,error))return 0;
    const uint64_t budget=(uint64_t)n[3];
    const uint32_t cap=(uint32_t)cap_field;
    c->selection=(BarrySymbologySelection){(uint32_t)n[4],(uint32_t)n[5],(uint32_t)n[6],
        (uint32_t)n[7],itf_min,itf_max,(uint32_t)qr_subtypes,(uint32_t)pdf417_subtypes,
        (uint32_t)databar_subtypes,(uint32_t)databar_read_linked_component};
    int ok=call(c,mode,pixels,len,(uint32_t)n[0],(uint32_t)n[1],(size_t)n[2],budget,cap,supplied,error);
    free(pixels);if(ok)json_result(c,mode,budget,cap);return ok;
}

/* Independent ISO encodings render self-test pixels before public calls. */
static const char *L[]={"0001101","0011001","0010011","0111101","0100011","0110001","0101111","0111011","0110111","0001011"};
static const char *G[]={"0100111","0110011","0011011","0100001","0011101","0111001","0000101","0010001","0001001","0010111"};
static const char *texts[]={"4006381333931","96385074","036000291452","04252614"};
/** Independently encode known EAN/UPC digits into grayscale pixels and body truth. */
static uint8_t *fixture(size_t kind,BarryRegion *region) {
    const char *digits[]={texts[0],texts[1],"0036000291452","425261"};
    const char *parity[]={"LGLLGG","LLLL","LLLLLL","GLGGLL"};
    char bits[96]="101";size_t half=kind==1?4:6,offset=kind==1?0:1;
    if(kind==3) {
        for(size_t i=0;i<6;i++)strcat(bits,(parity[kind][i]=='L'?L:G)[digits[kind][i]-'0']);
        strcat(bits,"010101");
    } else {
        for(size_t i=0;i<half;i++)strcat(bits,(parity[kind][i]=='L'?L:G)[digits[kind][i+offset]-'0']);
        strcat(bits,"01010");
        for(size_t i=offset+half;i<strlen(digits[kind]);i++) {
            size_t at=strlen(bits);for(size_t k=0;k<7;k++)bits[at+k]=L[digits[kind][i]-'0'][k]=='0'?'1':'0';bits[at+7]=0;
        }
        strcat(bits,"101");
    }
    size_t left=320-strlen(bits)*3/2,right=left+strlen(bits)*3;
    uint8_t *pixels=malloc(640*480);if(!pixels)return NULL;memset(pixels,255,640*480);
    for(size_t y=180;y<300;y++)for(size_t i=0;i<strlen(bits);i++)if(bits[i]=='1')memset(pixels+y*640+left+i*3,0,3);
    *region=(BarryRegion){.left=(uint32_t)left,.top=180,.right=(uint32_t)right,.bottom=300,
        .corners={(double)left,180,(double)right,180,(double)right,300,(double)left,300}};
    return pixels;
}

/** Validate the exact independently expected retail record and physical votes. */
static int expected_ean_upc(const BarryBarcode *b,size_t kind,int supplemented) {
    static const uint8_t subtypes[]={BARRY_EAN_UPC_EAN_13,BARRY_EAN_UPC_EAN_8,BARRY_EAN_UPC_UPC_A,BARRY_EAN_UPC_UPC_E};
    const BarryEanUpcInfo *info=barry_barcode_ean_upc(b);
    return b->symbology==BARRY_EAN_UPC && info && info->subtype==subtypes[kind]
        && info->supplement_length==(supplemented?2:0)
        && !strcmp(b->text,supplemented?"400638133393105":texts[kind])
        && b->votes>=2 && b->votes<=b->scanlines && b->scanlines<=21;
}
/** Construct padded rows deliberately omitting unused padding after the final row. */
static uint8_t *padding(const uint8_t *pixels) {
    uint8_t *p=malloc(647*479+640);if(!p)return NULL;memset(p,73,647*479+640);
    for(size_t y=0;y<480;y++)memcpy(p+y*647,pixels+y*640,640);return p;
}
/** Fingerprint bytes to detect mutation, not to authenticate external resources. */
static uint64_t fingerprint(const uint8_t *pixels,size_t length) {
    uint64_t value=UINT64_C(14695981039346656037);
    for(size_t i=0;i<length;i++){value^=pixels[i];value*=UINT64_C(1099511628211);}
    return value;
}
/** Compare only the active Aztec member; its arrays have validated zero tails. */
static int same_aztec(const BarryAztecInfo *a,const BarryAztecInfo *b) {
    return a->payload_length==b->payload_length && a->sequence_id_length==b->sequence_id_length
        && a->has_text==b->has_text && a->compact==b->compact && a->layers==b->layers
        && a->data_codewords==b->data_codewords && a->corrected_codewords==b->corrected_codewords
        && a->mode_corrected_codewords==b->mode_corrected_codewords && a->eci_count==b->eci_count
        && a->gs1==b->gs1 && a->reader_initialization==b->reader_initialization
        && a->sequence_index==b->sequence_index && a->sequence_count==b->sequence_count
        && !memcmp(a->payload,b->payload,sizeof(a->payload))
        && !memcmp(a->eci_controls,b->eci_controls,sizeof(a->eci_controls));
}
static int same_maxicode(const BarryMaxiCodeInfo *a,const BarryMaxiCodeInfo *b) {
    return a->mode==b->mode && a->has_text==b->has_text && a->payload_length==b->payload_length
        && a->postal_code_length==b->postal_code_length
        && a->primary_corrected_codewords==b->primary_corrected_codewords
        && a->secondary_corrected_codewords==b->secondary_corrected_codewords
        && a->sequence_index==b->sequence_index && a->sequence_count==b->sequence_count
        && a->eci_count==b->eci_count && !memcmp(a->payload,b->payload,sizeof(a->payload))
        && !memcmp(a->postal_code,b->postal_code,sizeof(a->postal_code))
        && !memcmp(a->country_code,b->country_code,sizeof(a->country_code))
        && !memcmp(a->service_class,b->service_class,sizeof(a->service_class))
        && !memcmp(a->eci_controls,b->eci_controls,sizeof(a->eci_controls));
}

/** Both records have already passed the checked DataBar accessor. */
static int same_data_bar(const BarryDataBarInfo *a,const BarryDataBarInfo *b) {
    if(a->layout!=b->layout || a->data_rows!=b->data_rows || a->linkage!=b->linkage
       || a->primary_length!=b->primary_length || a->secondary_offset!=b->secondary_offset
       || a->packet_count!=b->packet_count || a->packet_bytes_length!=b->packet_bytes_length
       || memcmp(a->packet_bytes,b->packet_bytes,a->packet_bytes_length))return 0;
    for(size_t i=0;i<a->packet_count;i++)
        if(a->packets[i].offset!=b->packets[i].offset || a->packets[i].length!=b->packets[i].length
           || a->packets[i].identifier!=b->packets[i].identifier)return 0;
    return 1;
}

static int same_dotcode(const BarryDotCodeInfo *a,const BarryDotCodeInfo *b) {
    if(a->payload_length!=b->payload_length || a->has_text!=b->has_text
       || a->rows!=b->rows || a->columns!=b->columns || a->mask!=b->mask
       || a->corrected_codewords!=b->corrected_codewords || a->gs1!=b->gs1
       || a->reader_programming!=b->reader_programming || a->sequence_index!=b->sequence_index
       || a->sequence_count!=b->sequence_count || a->eci_count!=b->eci_count
       || memcmp(a->macro_format,b->macro_format,sizeof(a->macro_format))
       || memcmp(a->payload,b->payload,a->payload_length))return 0;
    for(size_t i=0;i<a->eci_count;i++)
        if(a->eci_controls[i].offset!=b->eci_controls[i].offset
           || a->eci_controls[i].assignment!=b->eci_controls[i].assignment)return 0;
    return 1;
}
static int same_han_xin(const BarryHanXinInfo *a,const BarryHanXinInfo *b) {
    if(a->payload_length!=b->payload_length || a->has_text!=b->has_text
        || a->version!=b->version || a->level!=b->level || a->mask!=b->mask
        || a->corrected_codewords!=b->corrected_codewords || a->gs1!=b->gs1
        || a->eci_count!=b->eci_count || memcmp(a->payload,b->payload,a->payload_length))return 0;
    for(size_t i=0;i<a->eci_count;i++)
        if(a->eci_controls[i].offset!=b->eci_controls[i].offset
            || a->eci_controls[i].assignment!=b->eci_controls[i].assignment)return 0;
    return 1;
}

/** Compare semantic independent record content across reuse without relying on padding. */
static int same_barcode(const BarryBarcode *a,const BarryBarcode *b) {
    return a->text_length==b->text_length && !memcmp(a->text,b->text,a->text_length)
        && a->symbology==b->symbology && a->left==b->left && a->top==b->top
        && a->right==b->right && a->bottom==b->bottom && !memcmp(a->corners,b->corners,sizeof(a->corners))
        && a->votes==b->votes && a->scanlines==b->scanlines && a->fit_error==b->fit_error
        && a->qr_info.version==b->qr_info.version && a->qr_info.level==b->qr_info.level
        && a->qr_info.mask==b->qr_info.mask && a->qr_info.corrected_codewords==b->qr_info.corrected_codewords
        && a->qr_info.fnc1==b->qr_info.fnc1 && a->qr_info.application_indicator==b->qr_info.application_indicator
        && a->qr_info.sequence_index==b->qr_info.sequence_index && a->qr_info.sequence_count==b->qr_info.sequence_count
        && a->qr_info.sequence_parity==b->qr_info.sequence_parity && a->qr_info.subtype==b->qr_info.subtype
        && a->dm_payload_length==b->dm_payload_length && !memcmp(a->dm_payload,b->dm_payload,sizeof(a->dm_payload))
        && !memcmp(&a->dm_info,&b->dm_info,sizeof(a->dm_info))
        && (a->symbology==BARRY_DOTCODE ? same_dotcode(&a->dotcode_info,&b->dotcode_info)
        : a->symbology==BARRY_GS1_DATABAR ? same_data_bar(&a->data_bar_info,&b->data_bar_info)
        : a->symbology==BARRY_MAXICODE ? same_maxicode(&a->maxicode_info,&b->maxicode_info)
        : a->symbology==BARRY_AZTEC ? same_aztec(&a->aztec_info,&b->aztec_info)
        : a->symbology==BARRY_EAN_UPC ? a->ean_upc_info.subtype==b->ean_upc_info.subtype
            && a->ean_upc_info.supplement_length==b->ean_upc_info.supplement_length
        : a->symbology==BARRY_ITF ? a->itf_info.subtype==b->itf_info.subtype
        : a->symbology==BARRY_HAN_XIN ? same_han_xin(&a->han_xin_info,&b->han_xin_info)
        : a->pdf417_info.has_text==b->pdf417_info.has_text
        && a->pdf417_info.variant==b->pdf417_info.variant
        && a->pdf417_info.rows==b->pdf417_info.rows && a->pdf417_info.columns==b->pdf417_info.columns
        && a->pdf417_info.error_correction_level==b->pdf417_info.error_correction_level
        && a->pdf417_info.error_correction_codewords==b->pdf417_info.error_correction_codewords
        && a->pdf417_info.corrected_codewords==b->pdf417_info.corrected_codewords
        && a->pdf417_info.eci==b->pdf417_info.eci
        && a->pdf417_info.reader_initialization==b->pdf417_info.reader_initialization
        && a->pdf417_info.payload_length==b->pdf417_info.payload_length
        && !memcmp(a->pdf417_info.payload,b->pdf417_info.payload,sizeof(a->pdf417_info.payload))
        && a->pdf417_info.eci_control_count==b->pdf417_info.eci_control_count
        && !memcmp(a->pdf417_info.eci_controls,b->pdf417_info.eci_controls,sizeof(a->pdf417_info.eci_controls))
        && a->pdf417_info.macro_segment_index==b->pdf417_info.macro_segment_index
        && a->pdf417_info.macro_last_segment==b->pdf417_info.macro_last_segment
        && a->pdf417_info.macro_file_id_length==b->pdf417_info.macro_file_id_length
        && !memcmp(a->pdf417_info.macro_file_id,b->pdf417_info.macro_file_id,sizeof(a->pdf417_info.macro_file_id))
        && a->pdf417_info.macro_optional_count==b->pdf417_info.macro_optional_count
        && !memcmp(a->pdf417_info.macro_optional_fields,b->pdf417_info.macro_optional_fields,sizeof(a->pdf417_info.macro_optional_fields)));
}
#define REQUIRE(condition,message) do {if(!(condition)){fail(error,message);goto failed;}}while(0)
static FILE *self_test_output(void) {
#ifdef _WIN32
    /* UCRT tmpfile uses the drive root, which a normal user cannot write. */
    wchar_t directory[MAX_PATH],path[MAX_PATH];
    DWORD length=GetTempPathW(MAX_PATH,directory);
    if(!length || length>=MAX_PATH || !GetTempFileNameW(directory,L"bry",0,path))return NULL;
    FILE *output=_wfopen(path,L"w+bD");
    if(!output)DeleteFileW(path);
    return output;
#else
    return tmpfile();
#endif
}

/** Exercise protocol rejection and native pointer/capacity/scalar safety contracts. */
static int protocol_self_test(Consumer *c,char *error) {
    const struct {int count;ArgChar *args[2];Mode mode;int ready,test;} valid[]={
        {0,{NULL},SCAN,0,0},{1,{ARG("--ready")},SCAN,1,0},
        {1,{ARG("--localize")},LOCALIZE,0,0},{1,{ARG("--decode-regions")},SUPPLIED,0,0},
        {2,{ARG("--ready"),ARG("--localize")},LOCALIZE,1,0},{2,{ARG("--localize"),ARG("--ready")},LOCALIZE,1,0},
        {2,{ARG("--ready"),ARG("--decode-regions")},SUPPLIED,1,0},{2,{ARG("--decode-regions"),ARG("--ready")},SUPPLIED,1,0},
        {1,{ARG("--self-test")},SCAN,0,1},{1,{ARG("--self-test-localization")},SCAN,0,2},
        {1,{ARG("--self-test-decode-regions")},SCAN,0,3}
    };
    ArgChar *self_tests[]={ARG("--self-test"),ARG("--self-test-localization"),ARG("--self-test-decode-regions")};
    Options options;char rejected[256];FILE *output=NULL;
    {
        BarryBarcode qr={0};
        qr.symbology=BARRY_QR_CODE;qr.votes=1;
        qr.qr_info=(BarryQRInfo){1,4,3,0,0,-1,-1,0,-1,BARRY_QR_MICRO_QR};
        qr.dm_info=(BarryDataMatrixInfo){0,0,0,-1,0,0,0,-1,0,-1,0,0,-1};
        qr.pdf417_info=absent_pdf417;
        BarrySymbologySelection selection=barry_symbology_selection_default();
        REQUIRE(valid_evidence(&qr) && requested_barcode(&qr,&selection),"valid Micro QR M1 rejected");
        selection.qr_subtypes=1u<<(BARRY_QR_MODEL_2-1);
        REQUIRE(!requested_barcode(&qr,&selection),"Micro QR accepted under Model 2 selection");
        qr.qr_info.corrected_codewords=1;
        REQUIRE(!valid_evidence(&qr),"corrected detection-only Micro QR accepted");
        qr.qr_info=(BarryQRInfo){4,2,3,14,0,-1,-1,0,-1,BARRY_QR_MICRO_QR};
        REQUIRE(valid_evidence(&qr),"valid Micro QR M4/Q rejected");
        qr.qr_info.corrected_codewords=15;
        REQUIRE(!valid_evidence(&qr),"Micro QR corrections exceeded physical parity");
        qr.qr_info=(BarryQRInfo){14,3,7,396,0,-1,1,2,255,BARRY_QR_MODEL_1};
        REQUIRE(valid_evidence(&qr),"valid Model 1 append rejected");
        qr.qr_info.fnc1=1;
        REQUIRE(!valid_evidence(&qr),"Model 1 FNC1 accepted");
    }
    {
        BarryBarcode dm={0};
        dm.symbology=BARRY_DATA_MATRIX;dm.votes=1;
        dm.qr_info=(BarryQRInfo){0,-1,-1,0,0,-1,-1,0,-1,0};
        dm.dm_info=(BarryDataMatrixInfo){0,144,144,-1,0,0,0,-1,0,-1,0,0,-1};
        dm.pdf417_info=absent_pdf417;
        dm.dm_payload_length=4096;
        for(size_t i=0;i<4096;i++)dm.dm_payload[i]=(uint8_t)i;
        REQUIRE(valid_evidence(&dm) && valid_text(dm.symbology,dm.text,dm.text_length),"binary DM boundary rejected");
        BarryBarcode retained=dm;dm.dm_payload[0]=99;
        REQUIRE(retained.dm_payload[0]==0 && retained.dm_payload[255]==255,"counted raw DM snapshot aliases");
        dm.dm_payload_length=4097;REQUIRE(!valid_evidence(&dm),"overcapacity DM accepted");
        dm.dm_payload_length=0;memset(dm.dm_payload,0,sizeof(dm.dm_payload));dm.dm_info.has_text=1;
        REQUIRE(valid_evidence(&dm),"available empty DM rejected");
        dm.dm_info.has_text=0;dm.text_length=1;dm.text[0]='x';
        REQUIRE(!valid_evidence(&dm),"unavailable nonempty DM text accepted");
    }
    {
        BarryBarcode pdf={0};
        pdf.symbology=BARRY_PDF417;pdf.votes=1;
        pdf.qr_info=(BarryQRInfo){0,-1,-1,0,0,-1,-1,0,-1,0};
        pdf.dm_info=(BarryDataMatrixInfo){0,0,0,-1,0,0,0,-1,0,-1,0,0,-1};
        pdf.pdf417_info=absent_pdf417;
        BarryPdf417Info *p=&pdf.pdf417_info;
        p->has_text=1;p->variant=2;p->rows=6;p->columns=2;
        p->error_correction_level=2;p->error_correction_codewords=8;p->corrected_codewords=2;
        p->reader_initialization=1;p->eci=3;
        p->payload_length=3;p->payload[1]=233;
        memcpy(pdf.text,"\0\xc3\xa9\0",4);pdf.text_length=4;
        p->eci_control_count=1;p->eci_controls[0]=(BarryPdf417ECI){0,927,3};
        p->macro_segment_index=99998;p->macro_last_segment=1;
        memcpy(p->macro_file_id,"000899",6);p->macro_file_id_length=6;
        p->macro_optional_fields[1]=928;p->macro_optional_count=2;
        REQUIRE(valid_evidence(&pdf) && valid_text(pdf.symbology,pdf.text,pdf.text_length),
            "counted PDF UTF8/bytes/ECI/Macro rejected");
        BarryBarcode retained=pdf;p->payload[1]=255;
        REQUIRE(retained.pdf417_info.payload[1]==233 && retained.text_length==4,
            "PDF payload and text snapshot aliases");
        p->payload[3]=1;REQUIRE(!valid_evidence(&pdf),"PDF payload tail accepted");p->payload[3]=0;
        p->eci_controls[1].control=927;REQUIRE(!valid_evidence(&pdf),"PDF ECI tail accepted");p->eci_controls[1].control=0;
        p->macro_file_id[6]='0';REQUIRE(!valid_evidence(&pdf),"PDF file ID tail accepted");p->macro_file_id[6]=0;
        p->macro_optional_fields[2]=1;REQUIRE(!valid_evidence(&pdf),"PDF optional tail accepted");p->macro_optional_fields[2]=0;
        p->macro_file_id[0]='9';REQUIRE(!valid_evidence(&pdf),"PDF file ID group above899 accepted");p->macro_file_id[0]='0';
        p->has_text=0;REQUIRE(!valid_evidence(&pdf),"unavailable nonempty PDF text accepted");
        memset(pdf.text,0,sizeof(pdf.text));pdf.text_length=0;
        p->eci_controls[1]=(BarryPdf417ECI){1,926,810899};
        p->eci_controls[2]=(BarryPdf417ECI){3,925,811799};p->eci_control_count=3;
        REQUIRE(valid_evidence(&pdf),"binary PDF ECI controls rejected");
        p->eci_controls[2].offset=4;REQUIRE(!valid_evidence(&pdf),"out-of-payload ECI offset accepted");p->eci_controls[2].offset=3;
        p->eci_controls[2].assignment=811800;REQUIRE(!valid_evidence(&pdf),"out-of-range ECI assignment accepted");p->eci_controls[2].assignment=811799;
        p->payload_length=4096;for(size_t i=0;i<4096;i++)p->payload[i]=(uint8_t)i;
        p->eci_control_count=928;
        for(size_t i=0;i<928;i++)p->eci_controls[i]=(BarryPdf417ECI){(uint32_t)i,927,3};
        p->macro_file_id_length=2784;
        for(size_t i=0;i<2784;i+=3)memcpy(p->macro_file_id+i,"899",3);
        p->macro_optional_count=928;for(size_t i=0;i<928;i++)p->macro_optional_fields[i]=928;
        REQUIRE(valid_evidence(&pdf),"maximum PDF counted arrays rejected");
        p->payload_length=4097;REQUIRE(!valid_evidence(&pdf),"PDF overcapacity accepted");p->payload_length=4096;
        p->eci_control_count=929;REQUIRE(!valid_evidence(&pdf),"PDF ECI overcapacity accepted");p->eci_control_count=928;
        p->macro_file_id_length=2785;REQUIRE(!valid_evidence(&pdf),"PDF file ID overcapacity accepted");p->macro_file_id_length=2784;
        p->macro_optional_count=929;REQUIRE(!valid_evidence(&pdf),"PDF optional overcapacity accepted");p->macro_optional_count=928;
        p->variant=3;p->rows=14;p->columns=1;
        p->error_correction_level=-1;p->error_correction_codewords=7;
        REQUIRE(valid_evidence(&pdf),"catalogued MicroPDF metadata rejected");
        BarrySymbologySelection selection=barry_symbology_selection_default();
        selection.pdf417_subtypes=1u<<(BARRY_PDF417_MICROPDF417-1);
        REQUIRE(requested_barcode(&pdf,&selection),"Micro evidence rejected in PDF417 family");
        selection.pdf417_subtypes=1u<<(BARRY_PDF417_STANDARD-1);
        REQUIRE(!requested_barcode(&pdf,&selection),"Micro evidence accepted as Standard PDF417");
        p->rows=13;REQUIRE(!valid_evidence(&pdf),"uncatalogued MicroPDF layout accepted");p->rows=14;
        pdf.symbology=BARRY_CODE_39;pdf.votes=2;pdf.scanlines=2;
        REQUIRE(!valid_evidence(&pdf),"PDF metadata accepted on linear record");
        pdf.pdf417_info=absent_pdf417;
        REQUIRE(valid_evidence(&pdf),"absent PDF metadata rejected");
    }
    {
        BarryBarcode aztec={0};
        aztec.symbology=BARRY_AZTEC;aztec.votes=1;
        aztec.qr_info=(BarryQRInfo){0,-1,-1,0,0,-1,-1,0,-1,0};
        aztec.dm_info=(BarryDataMatrixInfo){0,0,0,-1,0,0,0,-1,0,-1,0,0,-1};
        BarryAztecInfo *a=&aztec.aztec_info;
        a->compact=1;a->layers=1;a->data_codewords=9;
        a->payload_length=4;a->payload[1]=255;a->payload[2]=65;
        a->sequence_index=0;a->sequence_count=2;a->sequence_id_length=1;a->payload[4]=77;
        REQUIRE(valid_evidence(&aztec),"active Aztec binary or append data rejected");
        BarryBarcode retained=aztec;
        REQUIRE(same_barcode(&retained,&aztec),"active Aztec snapshots differ");
        a->payload[4]=76;
        REQUIRE(!same_barcode(&retained,&aztec),"Aztec append snapshot aliases active buffer");
        a->sequence_id_length=8192;
        REQUIRE(!valid_evidence(&aztec),"Aztec combined bank overflow accepted");
        a->sequence_id_length=1;a->eci_count=1;a->eci_controls[0].offset=5;
        REQUIRE(!valid_evidence(&aztec),"Aztec out-of-payload ECI offset accepted");
        a->eci_controls[0].offset=4;
        REQUIRE(valid_evidence(&aztec),"Aztec end-of-payload ECI offset rejected");
        a->eci_controls[1].assignment=26;
        REQUIRE(!valid_evidence(&aztec),"nonzero Aztec ECI tail accepted");
    }
    for(size_t i=0;i<sizeof(valid)/sizeof(*valid);i++) {
        REQUIRE(parse_options(valid[i].count,valid[i].args,&options,error),"valid consumer options rejected");
        REQUIRE(options.mode==valid[i].mode && options.ready==valid[i].ready && options.test==valid[i].test,
            "consumer options selected wrong lifecycle or operation");
    }
    {
        ArgChar *invalid[][2]={{ARG("--ready"),ARG("--ready")},{ARG("--localize"),ARG("--localize")},
            {ARG("--decode-regions"),ARG("--decode-regions")},{ARG("--localize"),ARG("--decode-regions")},
            {ARG("--decode-regions"),ARG("--localize")},{ARG("--unknown"),ARG("--ready")}};
        for(size_t i=0;i<sizeof(invalid)/sizeof(*invalid);i++)
            REQUIRE(!parse_options(2,invalid[i],&options,rejected),"duplicate/conflicting consumer options accepted");
        for(size_t i=0;i<sizeof(self_tests)/sizeof(*self_tests);i++) {
            ArgChar *mixed[2]={self_tests[i],ARG("--ready")};
            REQUIRE(!parse_options(2,mixed,&options,rejected),"self-test mixed with readiness");
            mixed[0]=ARG("--ready");mixed[1]=self_tests[i];
            REQUIRE(!parse_options(2,mixed,&options,rejected),"readiness mixed with self-test");
            mixed[0]=self_tests[i];mixed[1]=ARG("--localize");
            REQUIRE(!parse_options(2,mixed,&options,rejected),"self-test mixed with operation");
            mixed[0]=ARG("--decode-regions");mixed[1]=self_tests[i];
            REQUIRE(!parse_options(2,mixed,&options,rejected),"operation mixed with self-test");
        }
    }
    {
        char legacy[]="1\t1\t1\t0\t131071\t32\t/not-read";
        REQUIRE(!request(c,SCAN,legacy,strlen(legacy),rejected)
            && !strcmp(rejected,"incorrect protocol field count"),"previous TAB shape accepted");
        char abi12[]="1\t1\t1\t0\t262128\t15\t0\t32\t/not-read";
        REQUIRE(!request(c,SCAN,abi12,strlen(abi12),rejected)
            && !strcmp(rejected,"incorrect protocol field count"),"raw7 scan shape accepted");
        char abi12_supplied[]="1\t1\t1\t0\t262128\t15\t0\t0\t/not-read\t/not-read";
        REQUIRE(!request(c,SUPPLIED,abi12_supplied,strlen(abi12_supplied),rejected)
            && !strcmp(rejected,"incorrect protocol field count"),"raw7 supplied shape accepted");
        char abi13[]="1\t1\t1\t0\t523888\t15\t0\t7\t0\t-1\t32\t/not-read";
        REQUIRE(!request(c,LOCALIZE,abi13,strlen(abi13),rejected)
            && !strcmp(rejected,"incorrect protocol field count"),"raw8 shape accepted");
        char abi14[]="1\t1\t1\t0\t519792\t15\t0\t7\t0\t-1\t7\t3\t127\t32\t/not-read";
        REQUIRE(!request(c,SCAN,abi14,strlen(abi14),rejected)
            && !strcmp(rejected,"incorrect protocol field count"),"raw9 shape accepted");
        char old_mask[]="1\t1\t1\t0\t523888\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t32\t/not-read";
        REQUIRE(!request(c,LOCALIZE,old_mask,strlen(old_mask),rejected)
            && !strcmp(rejected,"requested symbology is unsupported by this native owner"),"retired bits accepted");
        char bad_policy[]="1\t1\t1\t0\t0\t15\t5\t7\t0\t-1\t7\t3\t127\t1\t0\t/not-read\t/not-read";
        REQUIRE(!request(c,SUPPLIED,bad_policy,strlen(bad_policy),rejected)
            && !strcmp(rejected,"invalid EAN/UPC selection"),"inactive invalid policy accepted");
        char bad_subtypes[]="1\t1\t1\t0\t0\t16\t0\t7\t0\t-1\t7\t3\t127\t1\t1\t/not-read";
        REQUIRE(!request(c,SCAN,bad_subtypes,strlen(bad_subtypes),rejected)
            && !strcmp(rejected,"invalid EAN/UPC selection"),"inactive invalid subtype bits accepted");
        char bad_itf_subtypes[]="1\t1\t1\t0\t0\t15\t0\t8\t0\t-1\t7\t3\t127\t1\t1\t/not-read";
        REQUIRE(!request(c,SCAN,bad_itf_subtypes,strlen(bad_itf_subtypes),rejected)
            && !strcmp(rejected,"invalid ITF subtype selection"),"inactive invalid ITF subtype bits accepted");
        struct {char line[80];const char *message;} bad_family_subtypes[]={
            {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t8\t3\t127\t1\t1\t/not-read","invalid QR subtype selection"},
            {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t4\t127\t1\t1\t/not-read","invalid PDF417 subtype selection"},
            {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t128\t1\t1\t/not-read","invalid DataBar subtype selection"},
            {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t2\t1\t/not-read","invalid DataBar linked-component selection"},
            {"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t-1\t1\t/not-read","invalid DataBar linked-component selection"},
        };
        for(size_t i=0;i<sizeof(bad_family_subtypes)/sizeof(*bad_family_subtypes);i++) {
            char *line=bad_family_subtypes[i].line;
            REQUIRE(!request(c,SCAN,line,strlen(line),rejected)
                && !strcmp(rejected,bad_family_subtypes[i].message),"inactive invalid nested selection accepted");
        }
        char bad_bounds[][80]={
            "1\t1\t1\t0\t0\t15\t0\t7\t-1\t-1\t7\t3\t127\t1\t1\t/not-read",
            "1\t1\t1\t0\t0\t15\t0\t7\t0\t-2\t7\t3\t127\t1\t1\t/not-read",
            "1\t1\t1\t0\t0\t15\t0\t7\t5\t4\t7\t3\t127\t1\t1\t/not-read",
            "1\t1\t1\t0\t0\t15\t0\t7\t2147483648\t-1\t7\t3\t127\t1\t1\t/not-read",
            "1\t1\t1\t0\t0\t15\t0\t7\t0\t2147483648\t7\t3\t127\t1\t1\t/not-read",
        };
        for(size_t i=0;i<sizeof(bad_bounds)/sizeof(*bad_bounds);i++)
            REQUIRE(!request(c,SCAN,bad_bounds[i],strlen(bad_bounds[i]),rejected)
                && !strcmp(rejected,"invalid ITF digit bounds"),"inactive invalid ITF bounds accepted");
        int32_t bound;
        REQUIRE(digit_bound("-1",1,&bound) && bound==-1
            && digit_bound("0",1,&bound) && bound==0
            && digit_bound("2147483647",0,&bound) && bound==INT32_MAX,"canonical signed wire bounds");
    }
    /* Exercise real scanner release, including read failure and fatal-handle silence.
     * No inference or mock protocol process is used for lifecycle coverage. */
    for(int kind=0;kind<4;kind++) {
        if(c->scanner==NULL && kind!=2)REQUIRE(initialize(c,0,error),error);
        output=self_test_output();REQUIRE(output,"lifecycle output allocation");
        int status=close_consumer(c,output,kind!=3,kind==1?1:0);
        REQUIRE(c->scanner==NULL,"closure retained native scanner");
        REQUIRE(status==((kind==1 || kind==2)?1:0),"closure status lost read/fatal-handle failure");
        REQUIRE(fseek(output,0,SEEK_SET)==0,"cannot rewind lifecycle output");
        if(kind==0) {
            char acknowledgement[32]={0};
            size_t length=fread(acknowledgement,1,sizeof(acknowledgement),output);
            REQUIRE(length==sizeof("{\"closed\":true}\n")-1
                && !memcmp(acknowledgement,"{\"closed\":true}\n",length),"clean close acknowledgement");
        } else REQUIRE(fgetc(output)==EOF && !ferror(output),"failed or non-ready close acknowledged");
        int closed=fclose(output);output=NULL;
        REQUIRE(closed==0,"cannot close lifecycle output");
    }
    REQUIRE(initialize(c,0,error),error);
    return 1;
failed:if(output)fclose(output);return 0;
}
/** Exercise supplied geometry with counted/control text and reusable caller-provided buffers. */
static int supplied_self_test(Consumer *c,char *error) {
    uint8_t *pixels=NULL,*padded=NULL;
    {
        const struct {uint32_t kind;const char *text;size_t length;} valid[]={
            {BARRY_CODE_39," 00AZ-. $/+% ",sizeof(" 00AZ-. $/+% ")-1},
            {BARRY_CODE_93,"\0\n\177 001",7},
            {BARRY_ITF,"00",2},{BARRY_ITF,"10012345000018",14},
            {BARRY_ITF,"10012345000017",14},{BARRY_ITF,"0",1},{BARRY_ITF,"000",3},
            {BARRY_QR_CODE,"",0},{BARRY_QR_CODE,"\0\n\xc3\xa9\xf0\x9f\x98\x80",8},
            {BARRY_PDF417,"\0\n\xc3\xa9",4},{BARRY_PDF417,"",0},{BARRY_AZTEC,"\0\n\xc3\xa9",4},
            {BARRY_DOTCODE,"",0},{BARRY_DOTCODE,"A\0",2},
            {BARRY_GS1_DATABAR,"10ABC\x1d" "21123",sizeof("10ABC\x1d" "21123")-1}
        },invalid[]={
            {BARRY_CODE_39,"",0},{BARRY_CODE_39,"*",1},{BARRY_CODE_39,"a",1},
            {BARRY_CODE_39,"A\0",2},{BARRY_CODE_39,"\xc3\xa9",2},
            {BARRY_CODE_93,"",0},{BARRY_CODE_93,"\x80",1},
            {BARRY_ITF,"",0},{1,"00",2},{8,"00",2},{9,"00",2},{BARRY_DOTCODE,"\xff",1},
            {BARRY_QR_CODE,"\xc0\x80",2},{BARRY_QR_CODE,"\xed\xa0\x80",3},
            {BARRY_QR_CODE,"\xf4\x90\x80\x80",4},{BARRY_QR_CODE,"\xc3",1},
            {BARRY_PDF417,"\xc3",1},{BARRY_PDF417,"\xc0\x80",2},{13,"",0},
            {BARRY_GS1_DATABAR,"",0},{BARRY_GS1_DATABAR,"10\nABC",6}
        };
        REQUIRE(BARRY_CODE_128==5 && BARRY_CODE_39==6 && BARRY_CODE_93==7
            && BARRY_QR_CODE==10 && BARRY_DATA_MATRIX==11
            && BARRY_PDF417==12 && BARRY_AZTEC==14
            && BARRY_MAXICODE==15 && BARRY_GS1_DATABAR==16 && BARRY_DOTCODE==17
            && BARRY_EAN_UPC==18 && BARRY_ITF==19 && BARRY_HAN_XIN==20,"ABI16 format IDs");
        for(size_t i=0;i<sizeof(valid)/sizeof(*valid);i++)
            REQUIRE(valid_text(valid[i].kind,valid[i].text,valid[i].length),"valid new counted text rejected");
        for(size_t i=0;i<sizeof(invalid)/sizeof(*invalid);i++)
            REQUIRE(!valid_text(invalid[i].kind,invalid[i].text,invalid[i].length),"malformed new counted text accepted");
        char boundary[130];memset(boundary,'A',sizeof(boundary));
        REQUIRE(valid_text(BARRY_CODE_39,boundary,64) && !valid_text(BARRY_CODE_39,boundary,65),"Code39 text bound");
        memset(boundary,0,sizeof(boundary));
        REQUIRE(valid_text(BARRY_CODE_93,boundary,120) && !valid_text(BARRY_CODE_93,boundary,121),"Code93 counted NUL bound");
        memset(boundary,'0',sizeof(boundary));
        REQUIRE(valid_text(BARRY_ITF,boundary,128) && !valid_text(BARRY_ITF,boundary,130),"ITF digit bound");
        char qr_boundary[8193];memset(qr_boundary,'0',sizeof(qr_boundary));
        REQUIRE(valid_text(BARRY_QR_CODE,qr_boundary,8192)
            && !valid_text(BARRY_QR_CODE,qr_boundary,8193),"QR UTF8 text bound");
        REQUIRE(!valid_text(BARRY_CODE_128,qr_boundary,257),"linear UTF8 bound remains 256");
        REQUIRE(valid_text(BARRY_GS1_DATABAR,qr_boundary,512)
            && !valid_text(BARRY_GS1_DATABAR,qr_boundary,513),"DataBar ASCII text bound");
        const char dm_utf8[]={0,(char)0xc3,(char)0xa9,0};
        REQUIRE(valid_text(BARRY_DATA_MATRIX,dm_utf8,sizeof(dm_utf8)),
            "Data Matrix counted UTF8 must preserve embedded NUL and transcoding");
    }
    {
        BarryBarcode b={0};
        b.symbology=BARRY_ITF;
        b.votes=b.scanlines=2;
        b.qr_info=(BarryQRInfo){0,-1,-1,0,0,-1,-1,0,-1,0};
        b.dm_info=(BarryDataMatrixInfo){0,0,0,-1,0,0,0,-1,0,-1,0,0,-1};
        b.itf_info.subtype=BARRY_ITF_STANDARD;
        memcpy(b.text,"10012345000018",14);b.text_length=14;
        REQUIRE(valid_evidence(&b),"standard ITF rejected a non-GTIN 14-digit payload");
        b.text[13]='7';
        REQUIRE(!valid_evidence(&b),"standard ITF accepted a valid GTIN-14");
        b.itf_info.subtype=BARRY_ITF_ITF_14;
        REQUIRE(valid_evidence(&b),"ITF-14 rejected a valid GTIN-14");
        b.text[13]='8';
        REQUIRE(!valid_evidence(&b),"ITF-14 accepted a bad checksum");
        b.text[13]='A';
        REQUIRE(!valid_evidence(&b),"ITF-14 accepted non-digit text");
        memcpy(b.text,"00123",5);b.text_length=5;
        b.itf_info.subtype=BARRY_ITF_STANDARD;
        REQUIRE(!valid_evidence(&b),"standard ITF accepted an odd digit count");
        b.itf_info.subtype=BARRY_ITF_IATA_2_OF_5;
        REQUIRE(valid_evidence(&b),"IATA rejected an odd digit count");
        b.text[0]=' ';REQUIRE(!valid_evidence(&b),"IATA accepted spaces");
        b.text[0]=0;REQUIRE(!valid_evidence(&b),"IATA accepted an embedded NUL");
        b.text[0]='0';
        BarrySymbologySelection only_iata={.enabled=UINT32_C(1)<<(BARRY_ITF-1),
            .itf_subtypes=2,.itf_min_length=5,.itf_max_length=5};
        REQUIRE(requested_barcode(&b,&only_iata),"eligible IATA record failed request validation");
        only_iata.itf_max_length=0;only_iata.itf_min_length=0;
        REQUIRE(!requested_barcode(&b,&only_iata),"IATA result exceeded submitted length bounds");
    }
    for(size_t kind=0;kind<4;kind++) {
        pixels=fixture(kind,&c->inputs[0]);REQUIRE(pixels,"fixture allocation");
        uint64_t before=fingerprint(pixels,640*480);
        REQUIRE(call(c,SUPPLIED,pixels,640*480,640,480,640,0,1,1,error),error);
        REQUIRE(c->count==1 && expected_ean_upc(&c->barcodes[0],kind,0) && c->localization==0
            && c->complete && c->stop==BARRY_LOCALIZATION_COMPLETE,"unlimited four-subtype supplied acceptance");
        BarryBarcode retained=c->barcodes[0],snapshot=retained;
        padded=padding(pixels);REQUIRE(padded,"padding allocation");
        uint64_t padded_before=fingerprint(padded,647*479+640);
        REQUIRE(call(c,SUPPLIED,padded,647*479+640,640,480,647,0,1,1,error),error);
        REQUIRE(c->count==1 && same_barcode(&snapshot,&c->barcodes[0]),"padding changes supplied results");
        const uint8_t blank=255;
        REQUIRE(call(c,SUPPLIED,&blank,1,1,1,1,0,0,0,error),error);
        REQUIRE(c->complete && c->count==0 && c->localization==0,"empty supplied decode");
        REQUIRE(same_barcode(&snapshot,&retained),"retained result changed on reuse");
        REQUIRE(fingerprint(pixels,640*480)==before && fingerprint(padded,647*479+640)==padded_before,"input pixels mutated");
        free(pixels);pixels=NULL;free(padded);padded=NULL;
    }
    {
        /* EAN-13 with independently encoded 05: start, L0, separator, G5. */
        static const char supplement[]="10110001101010111001";
        pixels=fixture(0,&c->inputs[0]);REQUIRE(pixels,"retail fixture allocation");
        const size_t left=c->inputs[0].right+9*3;
        for(size_t y=198;y<288;y++)for(size_t i=0;i<sizeof(supplement)-1;i++)
            if(supplement[i]=='1')memset(pixels+y*640+left+i*3,0,3);
        c->selection.enabled=0x20000;
        c->selection.ean_upc_subtypes=1;
        c->selection.supplement_policy=BARRY_EAN_UPC_REQUIRE_2;
        for(int i=0;i<2;i++) {
            const Mode mode=i?SUPPLIED:SCAN;
            REQUIRE(call(c,mode,pixels,640*480,640,480,640,0,i?1:32,i?1:0,error),error);
            REQUIRE(c->complete && c->count==1 && expected_ean_upc(&c->barcodes[0],0,1),
                "EAN/UPC exact supplement was not found through both endpoints");
        }
        c->selection.supplement_policy=BARRY_EAN_UPC_REQUIRE_5;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,0,32,0,error),error);
        REQUIRE(c->count==0 && (c->stop==BARRY_LOCALIZATION_COMPLETE || c->stop==BARRY_LOCALIZATION_WORK_LIMIT),
            "Require 5 did not reject the two-digit supplement");
        REQUIRE(call(c,SUPPLIED,pixels,640*480,640,480,640,0,1,1,error),error);
        REQUIRE(c->count==0 && (c->stop==BARRY_LOCALIZATION_COMPLETE || c->stop==BARRY_LOCALIZATION_WORK_LIMIT),
            "Require 5 supplied decode did not reject a two-digit supplement");
        c->selection=barry_symbology_selection_default();
        free(pixels);pixels=NULL;
    }
    /* Independent StartA,NUL,newline,CodeB,FNC4,'a',checksum1,stop. */
    pixels=malloc(640*480);REQUIRE(pixels,"Code128 fixture allocation");memset(pixels,255,640*480);
    {
        const char *widths="2114121114221422111141311141311211242221222331112";
        size_t x=185;
        for(size_t i=0;widths[i];i++) {
            size_t end=x+(size_t)(widths[i]-'0')*3;
            if(i%2==0)for(size_t y=180;y<300;y++)memset(pixels+y*640+x,0,end-x);
            x=end;
        }
        c->inputs[0]=(BarryRegion){.corners={185,220,455,220,455,260,185,260}};
        REQUIRE(call(c,SUPPLIED,pixels,640*480,640,480,640,0,1,1,error),error);
        const unsigned char expected[]={0,10,195,161};
        REQUIRE(c->count==1 && c->barcodes[0].symbology==BARRY_CODE_128
            && c->barcodes[0].text_length==sizeof(expected)
            && !memcmp(c->barcodes[0].text,expected,sizeof(expected)),"Code128 counted Unicode decode");
        BarryBarcode retained=c->barcodes[0];
        const uint8_t blank=255;
        REQUIRE(call(c,SUPPLIED,&blank,1,1,1,1,0,0,0,error),error);
        REQUIRE(retained.text_length==sizeof(expected) && !memcmp(retained.text,expected,sizeof(expected)),
            "Code128 owned Unicode snapshot");
    }
    free(pixels);pixels=NULL;
    {
        /* Independent Zint 2.15.0 module bank for ISO/IEC 24723's Limited
         * example (single leading pad bit per hex row; quiet margin separate). */
        static const char rows[][21]={
            "3c5b14c7d33ba79dd340","27c695c7bd7a7b9dd740","26681587237bde51d640",
            "3c541485dbf399c9d440","0182a6756a6578b34e00","2e7d598a959a874cb0a0"
        };
        static const size_t heights[]={2,2,2,2,1,10};
        static const char expected[]="01131123456789061701061510A123456";
        enum { MODULE=4, MARGIN=12, COLUMNS=79, WIDTH=(COLUMNS+2*MARGIN)*MODULE, HEIGHT=(19+2*MARGIN)*MODULE };
        pixels=malloc(WIDTH*HEIGHT);REQUIRE(pixels,"DataBar fixture allocation");memset(pixels,252,WIDTH*HEIGHT);
        size_t y=MARGIN*MODULE;
        for(size_t row=0;row<sizeof(heights)/sizeof(*heights);row++) {
            size_t end=y+heights[row]*MODULE;
            for(size_t x=0;x<COLUMNS;x++) {
                size_t bit=x+1;
                char digit=rows[row][bit/4];
                unsigned value=(unsigned)(digit<='9'?digit-'0':digit-'a'+10);
                if((value>>(3-bit%4))&1)
                    for(size_t yy=y;yy<end;yy++)memset(pixels+yy*WIDTH+(MARGIN+x)*MODULE,17,MODULE);
            }
            y=end;
        }
        c->inputs[0]=(BarryRegion){.corners={52,48,344,48,344,124,52,124}};
        c->selection.enabled=1u<<(BARRY_GS1_DATABAR-1);
        c->selection.qr_subtypes=1u<<(BARRY_QR_MICRO_QR-1);
        c->selection.pdf417_subtypes=1u<<(BARRY_PDF417_MICROPDF417-1);
        c->selection.databar_subtypes=1u<<(BARRY_DATABAR_SUBTYPE_LIMITED-1);
        for(Mode mode=SCAN;mode<=SUPPLIED;mode++) {
            REQUIRE(call(c,mode,pixels,WIDTH*HEIGHT,WIDTH,HEIGHT,WIDTH,0,mode==SUPPLIED?1:32,
                mode==SUPPLIED?1:0,error),error);
            REQUIRE(c->count>0 && c->complete,"nondefault Limited selection suppressed the expected output");
            if(mode==LOCALIZE)continue;
            REQUIRE(c->count==1 && c->barcodes[0].text_length==sizeof(expected)-1
                && !memcmp(c->barcodes[0].text,expected,sizeof(expected)-1),
                mode==SCAN?"DataBar ISO whole-frame bytes":"DataBar ISO supplied bytes");
            const BarryDataBarInfo *d=barry_barcode_data_bar(&c->barcodes[0]);
            REQUIRE(d && d->layout==BARRY_DATABAR_LIMITED && d->data_rows==1 && d->linkage==BARRY_DATABAR_CC_A
                && d->primary_length==16 && d->secondary_offset==16 && !d->packet_count,"DataBar ISO metadata");
        }
        c->selection.databar_read_linked_component=0;
        for(Mode mode=SCAN;mode<=SUPPLIED;mode++) {
            if(mode==LOCALIZE)continue;
            REQUIRE(call(c,mode,pixels,WIDTH*HEIGHT,WIDTH,HEIGHT,WIDTH,0,mode==SUPPLIED?1:32,
                mode==SUPPLIED?1:0,error),error);
            REQUIRE(c->count==1 && c->complete && c->barcodes[0].text_length==16
                && !memcmp(c->barcodes[0].text,expected,16),"DataBar primary-only text");
            const BarryDataBarInfo *d=barry_barcode_data_bar(&c->barcodes[0]);
            REQUIRE(d && d->layout==BARRY_DATABAR_LIMITED && d->data_rows==1 && d->linkage==BARRY_DATABAR_LINKED_UNREAD
                && d->primary_length==16 && !d->secondary_offset && !d->packet_count,"DataBar primary-only metadata");
        }
        c->selection.databar_read_linked_component=1;
        c->selection.databar_subtypes=1u<<(BARRY_DATABAR_SUBTYPE_EXPANDED-1);
        for(Mode mode=SCAN;mode<=SUPPLIED;mode++) {
            if(mode==LOCALIZE)continue;
            REQUIRE(call(c,mode,pixels,WIDTH*HEIGHT,WIDTH,HEIGHT,WIDTH,0,mode==SUPPLIED?1:32,
                mode==SUPPLIED?1:0,error),error);
            REQUIRE(c->count==0 && c->complete,"Expanded selection leaked a Limited symbol");
        }
        /* The selected parent with an empty subtype mask must not publish geometry. */
        c->selection.databar_subtypes=0;
        REQUIRE(call(c,LOCALIZE,pixels,WIDTH*HEIGHT,WIDTH,HEIGHT,WIDTH,0,32,0,error),error);
        REQUIRE(c->count==0 && c->complete,"empty DataBar subtype selection published geometry");
        c->selection.enabled=NATIVE_MASK & ~(1u<<(BARRY_GS1_DATABAR-1));
        REQUIRE(call(c,SUPPLIED,pixels,WIDTH*HEIGHT,WIDTH,HEIGHT,WIDTH,0,1,1,error),error);
        REQUIRE(c->count==0 || c->barcodes[0].symbology!=BARRY_GS1_DATABAR,"non-DataBar mask selected DataBar");
        c->selection=barry_symbology_selection_default();
        free(pixels);pixels=NULL;
    }
    memset(&c->inputs[0],0,sizeof(c->inputs[0]));
    {const uint8_t pixel=255;
        int32_t s=barry_decode_regions_gray(c->scanner,&pixel,1,1,1,1,c->inputs,1,1,c->selection,0,c->barcodes,1,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
        REQUIRE(s==BARRY_INVALID_ARGUMENT,"invalid geometry accepted at deadline");}
    return 1;
failed:free(pixels);free(padded);return 0;
}
/** Exercise scan/localization, padded extent, finite expiry and post-close snapshots. */
static int self_test(Consumer *c,int localize,char *error) {
    uint8_t *pixels=NULL,*padded=NULL;BarryRegion truth;
    pixels=fixture(0,&truth);REQUIRE(pixels,"fixture allocation");
    uint64_t before=fingerprint(pixels,640*480);
    {
        const char *bad[]={"[true]","[[0,0,1,1,1,0,0,1]]","[[0,0,0,0,0,0,0,0]]",
            "[[0,0,1,0,1,1,0,1,2]]","[[00,0,1,0,1,1,0,1]]","[]x","[[],]"};
        size_t count;
        for(size_t i=0;i<sizeof(bad)/sizeof(*bad);i++)
            REQUIRE(!parse_quads((const uint8_t *)bad[i],strlen(bad[i]),c->inputs,&count),"malformed JSON accepted");
        const char *good="[[0,0,1,0,1,1,0,1]]";
        REQUIRE(parse_quads((const uint8_t *)good,strlen(good),c->inputs,&count) && count==1,"valid JSON rejected");
        REQUIRE(!valid_path(ARG("relative.gray")) && !valid_path(ARG("/tmp/a\r.gray")),"invalid protocol path accepted");
#ifdef _WIN32
        REQUIRE(valid_path(L"C:\\B\u00e1rry \U0001f4f7\\a.gray") && valid_path(L"C:/a.gray")
            && valid_path(L"\\\\server\\share\\B\u00e1rry \U0001f4f7.gray")
            && valid_path(L"\\\\?\\UNC\\server\\share\\a.gray")
            && valid_path(L"\\\\?\\C:\\a.gray"),"absolute Windows protocol paths rejected");
        REQUIRE(!valid_path(L"C:a.gray") && !valid_path(L"\\a.gray") && !valid_path(L"\\\\server")
            && !valid_path(L"\\\\server\\\\a.gray") && !valid_path(L"\\\\.\\NUL"),"incomplete or device path accepted");
#endif
    }
    {int32_t s=barry_scan_gray(c->scanner,pixels,640*480,0,480,640,100,c->selection,0,32,c->barcodes,32,
        &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
        REQUIRE(s==BARRY_INVALID_ARGUMENT,"invalid dimensions accepted");
        s=barry_scan_gray(c->scanner,pixels,640*480,640,480,639,100,c->selection,0,32,c->barcodes,32,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
        REQUIRE(s==BARRY_INVALID_ARGUMENT,"invalid stride accepted");
        s=barry_scan_gray(c->scanner,pixels,0,640,480,640,100,c->selection,0,32,c->barcodes,32,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
        REQUIRE(s==BARRY_INVALID_ARGUMENT,"short image accepted");
        memset(c->barcodes,0x5a,sizeof(c->barcodes));BarryBarcode sentinel=c->barcodes[0];
        s=barry_scan_gray(c->scanner,pixels,640*480,640,480,640,1,c->selection,0,32,c->barcodes,1,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
        REQUIRE(s==BARRY_OUTPUT_TOO_SMALL && c->count==32 && !c->complete && c->elapsed==0 && c->localization==0
            && !memcmp(&sentinel,&c->barcodes[0],sizeof(sentinel)),"capacity preflight wrote records or searched");
        s=barry_scan_gray(c->scanner,pixels,640*480,640,480,640,1001,c->selection,0,32,c->barcodes,32,
            &c->count,&c->complete,&c->stop,&c->elapsed,&c->localization,&c->execution);
        REQUIRE(s==BARRY_OK && c->count>0,"budget above 1000 rejected");
        c->selection.enabled=0;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
        REQUIRE(c->complete && c->count==0,"empty set searched or retained results");
        const uint32_t matrix_masks[]={0x800,0x2000,0x4000};
        for(size_t i=0;i<sizeof(matrix_masks)/sizeof(*matrix_masks);i++) {
            c->selection.enabled=matrix_masks[i];
            REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
            REQUIRE(c->complete && c->count==0,"matrix-only selection decoded unrequested EAN");
        }
        c->selection.enabled=0x10000;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
        REQUIRE(c->complete && c->count==0,"DotCode-only selection decoded unrequested EAN");
        c->selection.enabled=0x18000;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
        REQUIRE(c->complete && c->count==0,"DataBar/DotCode selection decoded unrequested EAN");
        c->selection.enabled=0x40000;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
        REQUIRE(c->count==0 && (c->stop==BARRY_LOCALIZATION_COMPLETE || c->stop==BARRY_LOCALIZATION_DEADLINE),
            "ITF-only selection did not reject the retail symbol");
        c->selection.enabled=0x100000;
        REQUIRE(!call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),"unknown mask accepted");
        c->selection.enabled=0x1f8000;
        REQUIRE(!call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),"mixed known/unknown mask accepted");
        c->selection.enabled=0x1ffff;
        REQUIRE(!call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),"previous all mask accepted");
        c->selection.enabled=0x3fff0;
        REQUIRE(!call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),"ABI12 all mask accepted");
        c->selection.enabled=0x7fe70;
        REQUIRE(!call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),"ABI13 all mask accepted");
        c->selection.enabled=0x20000;
        c->selection.ean_upc_subtypes=1;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
        REQUIRE(c->count==1 && expected_ean_upc(&c->barcodes[0],0,0),"retail-only subset rejected");
        c->selection.ean_upc_subtypes=2;
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
        REQUIRE(c->count==0,"disabled subtype searched");
        c->selection.ean_upc_subtypes=0xf;
        static const uint32_t subsets[]={0x0670,0x0e70};
        for(size_t subset=0;subset<sizeof(subsets)/sizeof(*subsets);subset++) {
            c->selection.enabled=0x20000 | subsets[subset];
            REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1001,32,0,error),error);
            int found=0;for(size_t i=0;i<c->count;i++)found |= expected_ean_upc(&c->barcodes[i],0,0);
            REQUIRE(found,"explicit nonretail subset plus EAN/UPC rejected");
        }
        c->selection=barry_symbology_selection_default();}
    REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,1,32,0,error),error);
    REQUIRE(c->count==0 && !c->complete && c->stop==BARRY_LOCALIZATION_DEADLINE,"scan deadline contract");
    if(localize) {
        REQUIRE(call(c,LOCALIZE,pixels,640*480,640,480,640,0,32,0,error),error);
        REQUIRE(c->count>0 && c->complete && c->stop==BARRY_LOCALIZATION_COMPLETE,"unlimited rendered body was not localized");
        size_t count=c->count;BarryRegion retained[128];memcpy(retained,c->regions,count*sizeof(*retained));
        padded=padding(pixels);REQUIRE(padded,"padding allocation");
        REQUIRE(call(c,LOCALIZE,padded,647*479+640,640,480,647,1000,32,0,error),error);
        REQUIRE(c->count==count,"padding changes region count");
        for(size_t i=0;i<count;i++)REQUIRE(retained[i].left==c->regions[i].left && retained[i].top==c->regions[i].top
            && retained[i].right==c->regions[i].right && retained[i].bottom==c->regions[i].bottom
            && !memcmp(retained[i].corners,c->regions[i].corners,sizeof(retained[i].corners)),"padding changes localization geometry");
        REQUIRE(call(c,LOCALIZE,pixels,640*480,640,480,640,1,32,0,error),error);
        REQUIRE(c->count==0 && !c->complete && c->stop==BARRY_LOCALIZATION_DEADLINE,"localization deadline contract");
        uint8_t blank[35];memset(blank,255,sizeof(blank));
        REQUIRE(call(c,LOCALIZE,blank,sizeof(blank),7,5,7,0,32,0,error),error);
        REQUIRE(c->count==0 && c->complete && c->stop==BARRY_LOCALIZATION_COMPLETE,"unlimited localization retained stale regions or timed out");
        /* Caller-provided output remains readable after destroying the scanner. */
        barry_scanner_free(c->scanner);c->scanner=NULL;
        REQUIRE(valid_quad(retained[0].corners),"owned region lifetime");
    } else {
        REQUIRE(call(c,SCAN,pixels,640*480,640,480,640,0,32,0,error),error);
        int found=0;for(size_t i=0;i<c->count;i++)found |= expected_ean_upc(&c->barcodes[i],0,0);
        REQUIRE(found && c->complete && c->stop==BARRY_LOCALIZATION_COMPLETE,"unlimited rendered scan did not decode");
        REQUIRE(supplied_self_test(c,error),error);
        const uint8_t blank[35]={255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255};
        REQUIRE(call(c,SCAN,blank,sizeof(blank),7,5,7,0,32,0,error),error);
        REQUIRE(c->count==0 && c->complete && c->stop==BARRY_LOCALIZATION_COMPLETE,"unlimited blank scan retained output or timed out");
    }
    REQUIRE(fingerprint(pixels,640*480)==before,"input pixels mutated");
    free(pixels);free(padded);return 1;
failed:free(pixels);free(padded);return 0;
}
/** Return one line, clean EOF, or failure without treating a wire NUL as a terminator. */
static int read_line(char **line,size_t *capacity,size_t *length) {
#ifdef _WIN32
    size_t used=0;int byte;
    while((byte=fgetc(stdin))!=EOF) {
        if(!*capacity || used==*capacity-1) {
            if(*capacity>SIZE_MAX/2)return -1;
            size_t size=*capacity?*capacity*2:256;
            char *next=realloc(*line,size);
            if(!next)return -1;
            *line=next;*capacity=size;
        }
        if(byte=='\n')break;
        (*line)[used++]=(char)byte;
    }
    if(ferror(stdin))return -1;
    if(byte==EOF && !used)return 0;
    (*line)[used]=0;*length=used;
#else
    ssize_t count=getline(line,capacity,stdin);
    if(count<0)return feof(stdin) && !ferror(stdin)?0:-1;
    if(count && (*line)[count-1]=='\n')(*line)[--count]=0;
    *length=(size_t)count;
#endif
    return 1;
}

/** Construct once, process requests sequentially, and close before EOF acknowledgement. */
static int run_consumer(Options options) {
    static Consumer c; /* The 128 fixed-size records exceed the default Windows stack. */
    char error[256];
    Mode mode=options.mode;int test=options.test;
    if(!initialize(&c,options.participants,error)){json_error(error);return 1;}
    if(test) {
        int ok=protocol_self_test(&c,error);
        if(ok)ok=test==3?supplied_self_test(&c,error):self_test(&c,test==2,error);
        barry_scanner_free(c.scanner);
        if(ok)printf("{\"%s\":true}\n",test==3?"self_test_decode_regions":test==2?"self_test_localization":"self_test");else json_error(error);
        return ok?0:1;
    }
    if(options.ready) {
        const char *operation=mode==SCAN?"scan":mode==LOCALIZE?"find_regions":"decode_regions";
        if(barry_scanner_execution_info(c.scanner,&c.execution)!=BARRY_OK)return close_consumer(&c,stdout,0,1);
        printf("{\"ready\":true,\"operation\":\"%s\",\"protocol_version\":%d,\"options_contract\":%d,\"supported_symbologies\":%"PRIu32",\"execution\":",
            operation,RAW_PROTOCOL_VERSION,OPTIONS_CONTRACT_VERSION,barry_supported_symbologies());
        json_execution(&c.execution);
        if(puts("}")<0 || fflush(stdout)!=0)
            return close_consumer(&c,stdout,options.ready,1);
    }
    char *line=NULL;size_t capacity=0,length;int read;
    while((read=read_line(&line,&capacity,&length))>0) {
        if(!request(&c,mode,line,length,error))json_error(error);
        if(c.scanner==NULL || ferror(stdout)){free(line);return close_consumer(&c,stdout,options.ready,1);}
    }
    if(read<0)fprintf(stderr,"cannot read consumer request\n");
    free(line);return close_consumer(&c,stdout,options.ready,read<0);
}

int consumer_main(int argc,ArgChar **argv) {
    Options options;char error[256];
#ifdef BARRY_CONSUMER_SHARED
    const char *usage_prefix=" --library ABSOLUTE_PATH";
    if(argc<3 || argcmp(argv[1],ARG("--library"))) {
        fputs("shared consumer requires a --library ABSOLUTE_PATH prefix\n",stderr);return 2;
    }
    const ArgChar *path=argv[2];
    if(!valid_path(path)) {
        fputs("--library requires an absolute path without control characters\n",stderr);return 2;
    }
#ifdef _WIN32
    const wchar_t *extension=wcsrchr(path,L'.');
    if(!extension || _wcsicmp(extension,L".dll")) {
        fputs("--library requires an explicit .dll filename\n",stderr);return 2;
    }
#endif
    argc-=2;argv+=2;
#else
    const char *usage_prefix="";
#endif
    if(!parse_options(argc-1,argv+1,&options,error)) {
        fprintf(stderr,"%s\nusage: barry-consumer%s [--ready] [--localize|--decode-regions] or --self-test|--self-test-localization|--self-test-decode-regions\n",error,usage_prefix);
        return 2;
    }
#ifdef _WIN32
    LARGE_INTEGER frequency;
    if((!options.test && _setmode(_fileno(stdin),_O_BINARY)==-1) || _setmode(_fileno(stdout),_O_BINARY)==-1
        || !QueryPerformanceFrequency(&frequency)) {
        fputs("cannot initialize binary I/O or monotonic clock\n",stderr);return 1;
    }
    counter_seconds=1.0/(double)frequency.QuadPart;
#endif
#ifdef BARRY_CONSUMER_SHARED
    NativeLibrary library=open_library(path,error);
    if(!library){json_error(error);return 1;}
    int status=run_consumer(options);
    close_library(library);
    return status;
#else
    return run_consumer(options);
#endif
}
