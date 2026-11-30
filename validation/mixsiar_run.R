# Usage: Rscript mixsiar_run.R <case_dir> <means|raw> <out.csv> [seed]
suppressPackageStartupMessages({library(MixSIAR); library(jsonlite)})
args <- commandArgs(TRUE); d <- args[1]; dtype <- args[2]; out <- args[3]
cfg <- fromJSON(file.path(d, "case.json"))
seed <- if (length(args) >= 4) as.integer(args[4]) else 1L
set.seed(seed)
fac <- if (is.null(cfg$factor)) NULL else cfg$factor
mix <- load_mix_data(filename = file.path(d, "mix.csv"), iso_names = cfg$iso,
                     factors = fac, fac_random = if (is.null(fac)) NULL else cfg$fac_random,
                     fac_nested = if (is.null(fac)) NULL else FALSE,
                     cont_effects = if (is.null(cfg$cont)) NULL else cfg$cont)
sfile <- if (dtype == "raw") file.path(d, "src_raw.csv") else file.path(d, "src_means.csv")
source <- load_source_data(filename = sfile, source_factors = NULL, conc_dep = cfg$conc_dep, data_type = dtype, mix)
discr <- load_discr_data(filename = file.path(d, "discr.csv"), mix)
mf <- tempfile(fileext = ".txt")
write_JAGS_model(mf, cfg$resid, cfg$process, mix, source)
t0 <- Sys.time()
jags <- run_model(run = cfg$run, mix, source, discr, mf, alpha.prior = 1, cfg$resid, cfg$process)
secs <- as.numeric(difftime(Sys.time(), t0, units = "secs"))
sl <- jags$BUGSoutput$sims.list; src <- source$source_names
summ <- function(x) c(mean = mean(x), sd = sd(x), q025 = unname(quantile(x, .025)), q50 = unname(quantile(x, .5)), q975 = unname(quantile(x, .975)))
rows <- list()
add <- function(q, lev, M) for (k in seq_along(src)) rows[[length(rows) + 1]] <<- c(list(quantity = q, level = lev, source = src[k]), as.list(summ(M[, k])))
if (!is.null(sl$p.fac1)) {
  labs <- mix$FAC[[1]]$labels
  for (f in seq_along(labs)) add("level", as.character(labs[f]), sl$p.fac1[, f, ])
} else if (!is.null(cfg$cont) && !is.null(sl$p.ind)) {
  for (i in seq_len(dim(sl$p.ind)[2])) add("individual", as.character(i), sl$p.ind[, i, ])
} else add("global", "global", sl$p.global)
res <- do.call(rbind, lapply(rows, as.data.frame))
rh <- jags$BUGSoutput$summary[, "Rhat"]; ne <- jags$BUGSoutput$summary[, "n.eff"]
pk <- grepl("^p\\.", names(rh))
res$max_rhat_p <- max(rh[pk], na.rm = TRUE); res$min_neff_p <- min(ne[pk], na.rm = TRUE); res$seconds <- secs; res$data_type <- dtype
res$draws <- nrow(sl$p.global); res$DIC <- jags$BUGSoutput$DIC
write.csv(res, out, row.names = FALSE)
cat("done", d, dtype, round(secs), "s; max Rhat(p)", round(max(rh[pk], na.rm = TRUE), 3), "\n")
