/**
 * app_config.c — Implémentation de app_config.h (C pur)
 */

#include "app_config.h"
#include <string.h>

app_backend_t app_backend_from_string(const char *s)
{
    if (s == NULL) {
        return APP_BACKEND_UNKNOWN;
    }
    if (strcmp(s, "udp") == 0) {
        return APP_BACKEND_UDP;
    }
    if (strcmp(s, "real") == 0) {
        return APP_BACKEND_REAL;
    }
    return APP_BACKEND_UNKNOWN;  /* REQ-FONC-002 : échec propre explicite */
}

const char *app_backend_to_string(app_backend_t backend)
{
    switch (backend) {
        case APP_BACKEND_UDP:  return "udp";
        case APP_BACKEND_REAL: return "real";
        default:               return "unknown";
    }
}
