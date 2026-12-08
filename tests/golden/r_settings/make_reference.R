# Reference output of R forecast for the method settings of the C++ engine (tests/test_cpp_engine.py,
# test_settings_match_r). Run from this folder:  Rscript make_reference.R
# Recorded with R 4.3.3 and forecast 8.21.1 (Ubuntu 24.04 packages r-base-core, r-cran-forecast).
#
# series.csv : 11 series, one per column, padded with NA (frequency 12); short.csv : 8 series of 5 to 14 values (frequency 1)
# r_long.csv : kind, spec, series, 6 forecasts.  kind 1 = ets(model, damped) for the rows of ets_specs.csv,
#              kind 2 = nnetar(p, size, repeats = 20) after set.seed(0) for the rows of nn_specs.csv (0 = not given),
#              kind 3 = auto.arima: spec 1 seasonal = FALSE; 2 defaults; 3 seasonal = FALSE, lambda = 0;
#                       4 max.p = 1, max.q = 1; 5 max.p = 0, max.q = 3; 6 max.p = 8, max.q = 0, seasonal = FALSE
#              kind 4 = tslm: spec 1 y ~ season; 2 y ~ trend
#              kind 5 = StructTS: spec 1 type = "level"; 2 "trend"; 3 "BSM"
# r_short.csv: spec, series, 6 forecasts of ets(model, damped) for the specs listed below (the small-sample branch)
suppressMessages(library(forecast))
fc <- function(expr) tryCatch(as.numeric(forecast(expr, h = 6)$mean), error = function(e) rep(NA, 6))
damped <- function(d) if (d == "auto") NULL else d == "yes"
x <- as.matrix(read.csv("series.csv", header = FALSE))
res <- list()
specs <- read.csv("ets_specs.csv", header = FALSE, stringsAsFactors = FALSE)
for (i in seq_len(nrow(specs))) for (j in seq_len(ncol(x))) {
  y <- ts(x[!is.na(x[, j]), j], frequency = 12)
  res[[length(res) + 1]] <- c(1, i, j, fc(ets(y, model = paste0(specs[i, 1], specs[i, 2], specs[i, 3]), damped = damped(specs[i, 4]))))
}
nn <- read.csv("nn_specs.csv", header = FALSE)
for (i in seq_len(nrow(nn))) for (j in seq_len(ncol(x))) {
  y <- ts(x[!is.na(x[, j]), j], frequency = 12)
  a <- list(y = y, repeats = 20)
  if (nn[i, 1] > 0) a$p <- nn[i, 1]
  if (nn[i, 2] > 0) a$size <- nn[i, 2]
  res[[length(res) + 1]] <- c(2, i, j, fc({ set.seed(0); do.call(nnetar, a) }))
}
for (k in 1:6) for (j in seq_len(ncol(x))) {
  y <- ts(x[!is.na(x[, j]), j], frequency = 12)
  res[[length(res) + 1]] <- c(3, k, j, fc(switch(k, auto.arima(y, seasonal = FALSE), auto.arima(y), auto.arima(y, seasonal = FALSE, lambda = 0),
    auto.arima(y, max.p = 1, max.q = 1), auto.arima(y, max.p = 0, max.q = 3), auto.arima(y, max.p = 8, max.q = 0, seasonal = FALSE))))
}
for (k in 1:2) for (j in seq_len(ncol(x))) {
  y <- ts(x[!is.na(x[, j]), j], frequency = 12)
  res[[length(res) + 1]] <- c(4, k, j, fc(if (k == 1) tslm(y ~ season) else tslm(y ~ trend)))
}
for (k in 1:3) for (j in seq_len(ncol(x))) {
  y <- ts(x[!is.na(x[, j]), j], frequency = 12)
  res[[length(res) + 1]] <- c(5, k, j, fc(StructTS(y, type = c("level", "trend", "BSM")[k])))
}
write.table(do.call(rbind, res), "r_long.csv", sep = ",", row.names = FALSE, col.names = FALSE)

s <- as.matrix(read.csv("short.csv", header = FALSE))
sp <- list(c("ZZZ", "auto"), c("ZAN", "yes"), c("ZAN", "no"), c("ZZN", "yes"), c("ZZN", "no"), c("AAN", "yes"), c("ZNN", "no"))
res <- list()
for (k in seq_along(sp)) for (j in seq_len(ncol(s))) {
  y <- ts(s[!is.na(s[, j]), j], frequency = 1)
  res[[length(res) + 1]] <- c(k, j, fc(ets(y, model = sp[[k]][1], damped = damped(sp[[k]][2]))))
}
write.table(do.call(rbind, res), "r_short.csv", sep = ",", row.names = FALSE, col.names = FALSE)
