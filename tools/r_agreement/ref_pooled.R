#!/usr/bin/env Rscript
# Reference forecasts in R for the pooled regression of tsfcore.
#
#   Rscript --vanilla ref_pooled.R <prepared folder> <output folder> <lag>
#
# Input : the folder written by `agree.py prepare` (train.bin, lengths.txt, names.txt, spec.txt).
# Output: forecasts.csv (series_name, h1..hH, 17 significant digits), fallbacks.csv, worker.txt.
#
# The model is fitted by stats::glm and forecast by stats::predict.glm; nothing is implemented here. The steps
# around the two calls are those of the pooled regression of the Monash Time Series Forecasting benchmark
# (Godahewa et al., 2021; models/global_models.R and utils/global_model_helper.R of its code), which tsfcore
# follows: every series is divided by its mean, the lagged values of all series are stacked into one table,
# one linear model without intercept is fitted on the table (y ~ Lag1 + ... + Lagk + 0), the forecasts are made
# one step at a time with the earlier forecasts as lags, and are multiplied by the mean of the series.

t_start <- proc.time()[["elapsed"]]
options(warn = 1)
args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: ref_pooled.R <prepared folder> <output folder> <lag>")
prep_dir <- args[1]; out_dir <- args[2]; lag <- as.integer(args[3])

spec_lines <- readLines(file.path(prep_dir, "spec.txt"))
spec <- setNames(sub("^[^=]*=", "", spec_lines), sub("=.*$", "", spec_lines))
H <- as.integer(spec[["horizon"]])
lengths <- as.numeric(readLines(file.path(prep_dir, "lengths.txt")))
series_names <- readLines(file.path(prep_dir, "names.txt"))
con <- file(file.path(prep_dir, "train.bin"), "rb")
values <- readBin(con, what = "double", n = sum(lengths), size = 8, endian = "little")
close(con)
if (length(values) != sum(lengths)) stop("train.bin does not have the length given by lengths.txt")
ends <- cumsum(lengths)
starts <- c(1, head(ends, -1) + 1)
n <- length(lengths)
if (any(lengths < lag + 1))
  stop(sprintf("series %s is too short for lag = %d", series_names[which(lengths < lag + 1)[1]], lag))

lag_names <- paste0("Lag", seq_len(lag))
means <- numeric(n)
parts <- vector("list", n)
last <- matrix(NA_real_, nrow = n, ncol = lag)
for (i in seq_len(n)) {
  y <- values[starts[i]:ends[i]]
  mu <- mean(y)
  if (mu == 0) mu <- 1
  y <- y / mu
  means[i] <- mu
  parts[[i]] <- stats::embed(y, lag + 1)
  last[i, ] <- rev(tail(y, lag))
}
train <- as.data.frame(do.call(rbind, parts))
colnames(train) <- c("y", lag_names)
fit <- stats::glm(stats::as.formula(paste("y ~", paste(lag_names, collapse = " + "), "+ 0")), data = train)

fc <- matrix(NA_real_, nrow = n, ncol = H)
for (j in seq_len(H)) {
  newdata <- as.data.frame(last)
  colnames(newdata) <- lag_names
  p <- suppressWarnings(as.numeric(stats::predict.glm(fit, newdata = newdata)))
  fc[, j] <- p
  last <- cbind(p, last[, -lag, drop = FALSE])
}
fc <- fc * means

dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
ok <- rowSums(!is.finite(fc)) == 0
tab <- data.frame(series_name = series_names[ok], apply(fc[ok, , drop = FALSE], 2, function(v) sprintf("%.17g", v)),
                  stringsAsFactors = FALSE)
names(tab) <- c("series_name", paste0("h", seq_len(H)))
write.csv(tab, file.path(out_dir, "forecasts.csv"), row.names = FALSE, quote = FALSE)
write.csv(data.frame(series_name = series_names[!ok], message = rep("forecast not finite", sum(!ok))),
          file.path(out_dir, "fallbacks.csv"), row.names = FALSE, quote = FALSE)
aliased <- names(stats::coef(fit))[is.na(stats::coef(fit))]
writeLines(c("method=pooled_regression", paste0("n_series=", n), paste0("n_done=", n), paste0("n_forecast=", sum(ok)),
             paste0("n_no_forecast=", sum(!ok)), "complete=yes",
             paste0("seconds=", round(proc.time()[["elapsed"]] - t_start, 1)), "cores=1", "reference=R glm",
             paste0("lag=", lag), paste0("rows=", nrow(train)), paste0("aliased=", paste(aliased, collapse = " ")),
             paste0("R=", R.version.string)), file.path(out_dir, "worker.txt"))
cat(sprintf("pooled_regression: %d series, lag %d, %d rows, %d with a forecast, %.0f s\n", n, lag, nrow(train), sum(ok),
            proc.time()[["elapsed"]] - t_start))
