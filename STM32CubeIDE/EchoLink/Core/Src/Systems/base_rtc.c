#include "Systems/base_rtc.h"
#include "main.h"
#include <time.h>

#define BASE_RTC_BKP_MAGIC  0x32F2U  // Magic number for already configured rtc

static RTC_HandleTypeDef hrtc;
static bool g_rtc_ready = false;

static bool BaseRtc_ConfigureClock(uint32_t *asynch_prediv, uint32_t *synch_prediv) {
    __HAL_RCC_PWR_CLK_ENABLE();
    HAL_PWR_EnableBkUpAccess();

    RCC_PeriphCLKInitTypeDef periph_clk = {0};
    periph_clk.PeriphClockSelection = RCC_PERIPHCLK_RTC;

    if(__HAL_RCC_GET_FLAG(RCC_FLAG_HSERDY) != RESET) {
        // Active HSE
        periph_clk.RTCClockSelection = RCC_RTCCLKSOURCE_HSE_DIV32;
        *asynch_prediv = 124U;
        *synch_prediv  = ((HSE_VALUE / 32U) / 125U) - 1U;
    } else {
        // Inactive HSE
        periph_clk.RTCClockSelection = RCC_RTCCLKSOURCE_LSI;
        *asynch_prediv = 127U;
        *synch_prediv  = 249U;
    }

    if(HAL_RCCEx_PeriphCLKConfig(&periph_clk) != HAL_OK) {
        return false;
    }
    __HAL_RCC_RTC_ENABLE();

    return true;
}

bool BaseRtc_Init(void) {
    uint32_t asynch_prediv = 0U;
    uint32_t synch_prediv  = 0U;

    if(!BaseRtc_ConfigureClock(&asynch_prediv, &synch_prediv)) {
        return false;
    }

    hrtc.Instance            = RTC;
    hrtc.Init.HourFormat     = RTC_HOURFORMAT_24;
    hrtc.Init.AsynchPrediv   = asynch_prediv;
    hrtc.Init.SynchPrediv    = synch_prediv;
    hrtc.Init.OutPut         = RTC_OUTPUT_DISABLE;
    hrtc.Init.OutPutRemap    = RTC_OUTPUT_REMAP_NONE;
    hrtc.Init.OutPutPolarity = RTC_OUTPUT_POLARITY_HIGH;
    hrtc.Init.OutPutType     = RTC_OUTPUT_TYPE_OPENDRAIN;

    if(HAL_RTC_Init(&hrtc) != HAL_OK) {
        return false;
    }

    if(HAL_RTCEx_BKUPRead(&hrtc, RTC_BKP_DR0) != BASE_RTC_BKP_MAGIC) {
        BaseRtc_SetEpoch(1767225600UL); // 2026-01-01 00:00:00 UTC
        HAL_RTCEx_BKUPWrite(&hrtc, RTC_BKP_DR0, BASE_RTC_BKP_MAGIC);
    }
    g_rtc_ready = true;

    return true;
}

uint32_t BaseRtc_GetEpoch(void) {
    if(!g_rtc_ready) {
        return 0U;
    }

    RTC_TimeTypeDef sTime = {0};
    RTC_DateTypeDef sDate = {0};

    HAL_RTC_GetTime(&hrtc, &sTime, RTC_FORMAT_BIN);
    HAL_RTC_GetDate(&hrtc, &sDate, RTC_FORMAT_BIN);

    struct tm t = {0};
    t.tm_year = (int)sDate.Year + 100; // RTC Year = 0..99 (2000..2099), tm_year = since 1900
    t.tm_mon  = (int)sDate.Month - 1;  // 0..11
    t.tm_mday = (int)sDate.Date;       // 1..31
    t.tm_hour = (int)sTime.Hours;
    t.tm_min  = (int)sTime.Minutes;
    t.tm_sec  = (int)sTime.Seconds;
    time_t epoch = mktime(&t);

    return (epoch > 0) ? (uint32_t)epoch : 0U;
}

bool BaseRtc_SetEpoch(uint32_t unix_epoch) {
    // RTC never initialised (BaseRtc_Init failed / not the base): no HAL access
    if(hrtc.Instance == NULL) {
        return false;
    }
    time_t raw = (time_t)unix_epoch;
    struct tm t;
    if(gmtime_r(&raw, &t) == NULL) {
        return false;
    }

    RTC_TimeTypeDef sTime = {0};
    RTC_DateTypeDef sDate = {0};

    sTime.Hours          = (uint8_t)t.tm_hour;
    sTime.Minutes        = (uint8_t)t.tm_min;
    sTime.Seconds        = (uint8_t)t.tm_sec;
    sTime.DayLightSaving = RTC_DAYLIGHTSAVING_NONE;
    sTime.StoreOperation = RTC_STOREOPERATION_RESET;

    sDate.WeekDay = (t.tm_wday == 0) ? RTC_WEEKDAY_SUNDAY : (uint8_t)t.tm_wday;
    sDate.Month   = (uint8_t)(t.tm_mon + 1);
    sDate.Date    = (uint8_t)t.tm_mday;
    sDate.Year    = (uint8_t)(t.tm_year >= 100 ? (t.tm_year - 100) : 0);

    if(HAL_RTC_SetTime(&hrtc, &sTime, RTC_FORMAT_BIN) != HAL_OK) {
        return false;
    }
    if(HAL_RTC_SetDate(&hrtc, &sDate, RTC_FORMAT_BIN) != HAL_OK) {
        return false;
    }

    return true;
}
