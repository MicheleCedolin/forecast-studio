#!/usr/bin/env Rscript
# Reference forecasts in R for the methods of tsfcore that are ports of R functions.
#
#   Rscript --vanilla ref_forecast.R <prepared folder> <method> <output folder> [budget in minutes] [cores]
#
# Input : the folder written by `agree.py prepare` (train.bin, lengths.txt, names.txt, spec.txt).
# Output: forecasts.csv (series_name, h1..hH, 17 significant digits), fallbacks.csv, worker.txt (versions, counts).
#
# Every model below is a call of an existing R function; nothing is implemented here. The calls are those of the R
# engine of Forecast Studio's full edition (branch python-edition, src/tsfstudio/r/lib/extra_models.R and
# local_models.R), which the C++ ports were written against.
#
# The series are processed in a random order that depends only on the number of series. When the time budget ends
# before the last series, the series done so far are a simple random sample of the dataset, and the comparison is
# made on them.

t_start <- proc.time()[["elapsed"]]
options(warn = 1)
args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: ref_forecast.R <prepared folder> <method> <output folder> [budget min] [cores]")
prep_dir <- args[1]; method <- args[2]; out_dir <- args[3]
budget <- if (length(args) >= 4) as.numeric(args[4]) * 60 else Inf
cores <- if (length(args) >= 5) as.integer(args[5]) else 1L
suppressPackageStartupMessages(library(forecast))

spec_lines <- readLines(file.path(prep_dir, "spec.txt"))
spec <- setNames(sub("^[^=]*=", "", spec_lines), sub("=.*$", "", spec_lines))
H <- as.integer(spec[["horizon"]])
seasonality <- as.numeric(strsplit(spec[["seasonality"]], ",")[[1]])
lengths <- as.numeric(readLines(file.path(prep_dir, "lengths.txt")))
series_names <- readLines(file.path(prep_dir, "names.txt"))
con <- file(file.path(prep_dir, "train.bin"), "rb")
values <- readBin(con, what = "double", n = sum(lengths), size = 8, endian = "little")
close(con)
if (length(values) != sum(lengths)) stop("train.bin does not have the length given by lengths.txt")
ends <- cumsum(lengths)
starts <- c(1, head(ends, -1) + 1)
n <- length(lengths)

.freq1 <- function(x) max(1, floor(frequency(x)))
.plain <- function(x, m = .freq1(x)) stats::ts(as.numeric(x), frequency = m)

# the M4 benchmark code: seasonality test and classical multiplicative adjustment
.m4_seasonality_test <- function(input, ppy) {
  tcrit <- 1.645
  if (length(input) < 3 * ppy) return(FALSE)
  xacf <- stats::acf(input, plot = FALSE)$acf[-1, 1, 1]
  clim <- tcrit / sqrt(length(input)) * sqrt(cumsum(c(1, 2 * xacf^2)))
  test_seasonal <- (abs(xacf[ppy]) > clim[ppy])
  if (is.na(test_seasonal)) FALSE else test_seasonal
}
.m4_deseasonalise <- function(y, fh) {
  ppy <- .freq1(y)
  input <- .plain(y, ppy)
  if (ppy > 1 && .m4_seasonality_test(input, ppy)) {
    dec <- stats::decompose(input, type = "multiplicative")
    list(des = input / dec$seasonal,
         si = head(rep(dec$seasonal[(length(dec$seasonal) - ppy + 1):length(dec$seasonal)], fh), fh))
  } else list(des = input, si = rep(1, fh))
}
.arima <- function(y, h) {
  fit <- tryCatch(forecast::auto.arima(y, lambda = 0), error = function(e)
    tryCatch(forecast::auto.arima(y), error = function(e2) forecast::auto.arima(y, seasonal = FALSE)))
  forecast::forecast(fit, h = h)$mean
}
.combine <- function(parts, h, fun, what) {
  fc <- lapply(parts, function(p) tryCatch(as.numeric(p()), error = function(e) NULL))
  fc <- Filter(function(f) !is.null(f) && length(f) == h && all(is.finite(f)), fc)
  if (length(fc) < 2) stop(paste("fewer than two of", what, "gave a forecast"))
  apply(do.call(rbind, fc), 2, fun)
}
.comb_eat <- function(y, h, fun) .combine(list(
  ets = function() forecast::forecast(forecast::ets(y), h = h)$mean,
  arima = function() .arima(y, h),
  theta = function() forecast::thetaf(y = y, h = h)$mean), h, fun, "ETS, ARIMA and Theta")

models <- list(
  # methods of the Monash benchmark code (already compared in the validation study of the software)
  snaive = function(y, h) forecast::snaive(y, h = h)$mean,
  ses = function(y, h) forecast::forecast(forecast::ses(y, h = h))$mean,
  theta = function(y, h) forecast::thetaf(y = y, h = h)$mean,
  ets = function(y, h) forecast::forecast(forecast::ets(y), h = h)$mean,
  arima = function(y, h) .arima(y, h),
  dhr_arima = function(y, h) {
    fit <- forecast::auto.arima(y, xreg = forecast::fourier(y, K = 1), seasonal = FALSE)
    forecast::forecast(fit, xreg = forecast::fourier(y, K = 1, h = h))$mean
  },
  tbats = function(y, h) forecast::forecast(forecast::tbats(y), h = h)$mean,
  # benchmarks
  naive = function(y, h) forecast::naive(y, h = h)$mean,
  drift = function(y, h) forecast::rwf(y, h = h, drift = TRUE)$mean,
  historic_average = function(y, h) forecast::meanf(y, h = h)$mean,
  naive2 = function(y, h) {
    d <- .m4_deseasonalise(y, h)
    as.numeric(forecast::naive(d$des, h = h)$mean) * d$si
  },
  comb_shd = function(y, h) {
    d <- .m4_deseasonalise(y, h)
    (as.numeric(forecast::ses(d$des, h = h)$mean) + as.numeric(forecast::holt(d$des, h = h, damped = FALSE)$mean) +
       as.numeric(forecast::holt(d$des, h = h, damped = TRUE)$mean)) / 3 * d$si
  },
  # exponential smoothing with a fixed form
  holt_ets = function(y, h) forecast::forecast(forecast::ets(y, model = "AAN"), h = h)$mean,
  holt_winters = function(y, h) {
    m <- .freq1(y)
    if (m <= 1) stop("Nonseasonal data")
    if (m > 24) stop(sprintf("period %d > max_season (24)", m))
    if (length(y) < 2 * m) stop(sprintf("period %d needs at least %d observations", m, 2 * m))
    forecast::forecast(forecast::ets(.plain(y, m), model = "AAA"), h = h)$mean
  },
  # decomposition
  stl_ets = function(y, h) forecast::stlf(y, h = h)$mean,
  stl_arima = function(y, h) forecast::forecast(forecast::mstl(y), method = "arima", h = h)$mean,
  # temporal aggregation
  thief = function(y, h) suppressWarnings(thief::thief(y, h = h, usemodel = "ets"))$mean,
  mapa = function(y, h) suppressWarnings(MAPA::mapa(y, fh = h, ifh = 0, comb = "w.mean", hybrid = TRUE,
                                                    model = "ZZZ", type = "ets"))$outfor,
  # regression, state space, neural network
  tslm = function(y, h) {
    m <- .freq1(y)
    y <- .plain(y, m)
    if (length(y) < 3) stop("tslm needs at least 3 observations")
    fit <- if (m > 1 && m <= 366 && length(y) >= 2 * m) forecast::tslm(y ~ trend + season) else forecast::tslm(y ~ trend)
    forecast::forecast(fit, h = h)$mean
  },
  bats = function(y, h) {
    y <- stats::ts(as.numeric(y))
    if (forecast:::is.constant(y)) return(rep(y[length(y)], h))
    forecast::forecast(forecast::bats(y, use.parallel = FALSE), h = h)$mean
  },
  struct_ts = function(y, h) {
    m <- .freq1(y)
    if (length(y) < 3) stop("StructTS needs at least 3 observations")
    seasonal <- m > 1 && m <= 24 && length(y) >= 2 * m
    y <- .plain(y, if (seasonal) m else 1)
    fit <- suppressWarnings(stats::StructTS(y, type = if (seasonal) "BSM" else "trend"))
    forecast::forecast(fit, h = h)$mean
  },
  nnetar = function(y, h) {
    y <- .plain(y)
    if (length(y) < 3) stop("Not enough data to fit a model")
    if (forecast:::is.constant(y)) return(rep(y[length(y)], h))
    RNGkind("Mersenne-Twister", "Inversion", "Rejection")
    set.seed(0L)
    forecast::forecast(forecast::nnetar(y, repeats = 20L), h = h)$mean
  },
  # combinations of the R functions above
  comb_eat = function(y, h) .comb_eat(y, h, mean),
  comb_eat_median = function(y, h) .comb_eat(y, h, stats::median)
)
if (!method %in% names(models)) stop(paste0("method '", method, "' has no R reference in this script"))
fun <- models[[method]]

one <- function(i) {
  y <- forecast::msts(values[starts[i]:ends[i]], seasonal.periods = seasonality)
  msg <- ""
  f <- tryCatch(as.numeric(suppressWarnings(fun(y, H))), error = function(e) {
    msg <<- conditionMessage(e)
    rep(NA_real_, H)
  })
  if (length(f) < H) f <- c(f, rep(NA_real_, H - length(f)))
  list(i = i, f = f[seq_len(H)], msg = msg)
}

RNGkind("Mersenne-Twister", "Inversion", "Rejection")
set.seed(20261216L + n)
ord <- sample.int(n)
done <- list()
chunk <- max(1L, cores) * 4L
pos <- 1L
while (pos <= n) {
  idx <- ord[pos:min(n, pos + chunk - 1L)]
  res <- if (cores > 1L) parallel::mclapply(idx, one, mc.cores = cores, mc.preschedule = FALSE) else lapply(idx, one)
  bad <- vapply(res, function(r) !is.list(r), logical(1))
  if (any(bad)) res[bad] <- lapply(idx[bad], function(i) list(i = i, f = rep(NA_real_, H), msg = "worker process failed"))
  done <- c(done, res)
  pos <- pos + length(idx)
  if (proc.time()[["elapsed"]] - t_start > budget) break
}

dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
k <- vapply(done, function(r) r$i, numeric(1))
o <- order(k)
fc <- do.call(rbind, lapply(done[o], function(r) r$f))
msg <- vapply(done[o], function(r) r$msg, character(1))
ok <- msg == "" & rowSums(!is.finite(fc)) == 0
tab <- data.frame(series_name = series_names[k[o]][ok], apply(fc[ok, , drop = FALSE], 2, function(v) sprintf("%.17g", v)),
                  stringsAsFactors = FALSE)
names(tab) <- c("series_name", paste0("h", seq_len(H)))
write.csv(tab, file.path(out_dir, "forecasts.csv"), row.names = FALSE, quote = FALSE)
msg[!ok & msg == ""] <- "forecast not finite"
write.csv(data.frame(series_name = series_names[k[o]][!ok], message = gsub("[\r\n,]", " ", msg[!ok])),
          file.path(out_dir, "fallbacks.csv"), row.names = FALSE, quote = FALSE)
pk <- c("forecast", "thief", "MAPA", "nnet")
ver <- vapply(pk, function(p) if (requireNamespace(p, quietly = TRUE)) as.character(packageVersion(p)) else "-", character(1))
writeLines(c(paste0("method=", method), paste0("n_series=", n), paste0("n_done=", length(done)),
             paste0("n_forecast=", sum(ok)), paste0("n_no_forecast=", sum(!ok)),
             paste0("complete=", if (length(done) == n) "yes" else "no"),
             paste0("seconds=", round(proc.time()[["elapsed"]] - t_start, 1)), paste0("cores=", cores),
             paste0("R=", R.version.string), paste0(pk, "=", ver)), file.path(out_dir, "worker.txt"))
cat(sprintf("%s: %d of %d series done, %d with a forecast, %.0f s\n", method, length(done), n, sum(ok),
            proc.time()[["elapsed"]] - t_start))
