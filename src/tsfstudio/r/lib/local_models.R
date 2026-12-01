# Local (per series) univariate models.
#
# SOURCE: reference/models/local_univariate_models.R (the study's original code).
# The model calls (forecast::ets, ses, thetaf, auto.arima, tbats, ...) and their parameters are UNCHANGED.
# One difference: the original's silent "error -> SNaive" fallback is now COUNTED (note_fallback), so a run can report
# how many series really got the SNaive forecast instead of the model's.
# The original's `warning(e)` calls flooded the log and were removed; the message is kept in the fallback record.
#
# Every function: (time_series: ts/msts, forecast_horizon) -> ts. ARIMA and DHR-ARIMA can also return a list
# (forecast, model) so that the model can be reused (rolling origin).

.fb <- new.env(parent = emptyenv())
.fb$msg <- NULL

reset_fallback <- function() { .fb$msg <- NULL }
note_fallback  <- function(model, e) { .fb$msg <- paste0(model, ": ", conditionMessage(e)) }
get_fallback   <- function() .fb$msg


# Calculate ets forecasts
get_ets_forecasts <- function(time_series, forecast_horizon){
  tryCatch(
    forecast(forecast:::ets(time_series), h = forecast_horizon)$mean
  , error = function(e) {
    note_fallback("ets", e)
    get_snaive_forecasts(time_series, forecast_horizon)
  })
}


# Calculate simple exponential smoothing forecasts
get_ses_forecasts <- function(time_series, forecast_horizon){
  tryCatch(
    forecast(forecast:::ses(time_series, h = forecast_horizon))$mean
  , error = function(e) {
    note_fallback("ses", e)
    get_snaive_forecasts(time_series, forecast_horizon)
  })
}


# Calculate theta forecasts
get_theta_forecasts <- function(time_series, forecast_horizon){
  tryCatch(
    forecast:::thetaf(y = time_series, h = forecast_horizon)$mean
  , error = function(e) {
    note_fallback("theta", e)
    get_snaive_forecasts(time_series, forecast_horizon)
  })
}


# Calculate auto.arima forecasts
# model: a previously fitted model (reused for rolling origin); NULL fits a new one.
get_arima_forecasts <- function(time_series, forecast_horizon, model = NULL){
  if(is.null(model)){
    fit <- NULL
    tryCatch({
      fit <- forecast:::auto.arima(time_series, lambda = 0)
    }, error = function(e) {
      tryCatch({
        fit <<- forecast:::auto.arima(time_series)
      }, error = function(e2){
        fit <<- forecast:::auto.arima(time_series, seasonal = FALSE)
      })
    })

    tryCatch({
      f <- forecast:::forecast.Arima(fit, h = forecast_horizon)$mean
      list(f, fit)
    }, error = function(e) {
      note_fallback("arima", e)
      f <- get_snaive_forecasts(time_series, forecast_horizon)
      list(f, fit)
    })
  }else{
    tryCatch(
      forecast(forecast:::Arima(time_series, model = model), h = forecast_horizon)$mean
    , error = function(e) {
      note_fallback("arima", e)
      get_snaive_forecasts(time_series, forecast_horizon)
    })
  }
}


# Calculate tbats forecasts
get_tbats_forecasts <- function(time_series, forecast_horizon){
  tryCatch(
    forecast(forecast:::tbats(time_series), h = forecast_horizon)$mean
  , error = function(e) {
    note_fallback("tbats", e)
    get_snaive_forecasts(time_series, forecast_horizon)
  })
}


# Calculate dynamic harmonic regression arima forecasts
# K: number of Fourier terms. The original code uses K = 1 (scalar); when the msts object has several seasonal
#    periods, forecast::fourier can fail in some versions ("number of periods and orders differ") and the series
#    falls back to SNaive. The fallbacks are counted; K can be repeated per period instead (worker parameter
#    fourier_k_per_period).
get_dhr_arima_forecasts <- function(time_series, forecast_horizon, model = NULL, K = 1){
  if(is.null(model)){
    tryCatch({
      xreg <- forecast:::fourier(time_series, K = K)
      model <- forecast:::auto.arima(time_series, xreg = xreg, seasonal = FALSE)
      xreg1 <- forecast:::fourier(time_series, K = K, h = forecast_horizon)
      f <- forecast(model, xreg = xreg1)$mean
      list(f, model)
    }, error = function(e) {
      note_fallback("dhr_arima", e)
      f <- get_snaive_forecasts(time_series, forecast_horizon)
      list(f, model)
    })
  }else{
    tryCatch({
      xreg <- forecast:::fourier(time_series, K = K)
      xreg1 <- forecast:::fourier(time_series, K = K, h = forecast_horizon)
      forecast(forecast:::Arima(time_series, model = model, xreg = xreg), xreg = xreg1)$mean
    }, error = function(e) {
      note_fallback("dhr_arima", e)
      get_snaive_forecasts(time_series, forecast_horizon)
    })
  }
}


# Calculate snaive forecasts
get_snaive_forecasts <- function(time_series, forecast_horizon){
  forecast:::snaive(time_series, h = forecast_horizon)$mean
}
