#!/usr/bin/env Rscript
# PlantVirusDB — headless phylodynamics runner
#
# Subcommands:
#   evolution  EvoTempo Mantel + RTT and DeepPoW Mode A (TDRP) on one evolution job
#   modeb      DeepPoW Mode B posterior-ensemble PoW calibration
#   drt        EvoTempo date-randomization XML generator (BEAST 1.x / 2.x)
#
# Core algorithms are sourced from the vendored MIT-licensed DeepPoW and
# EvoTempo repositories under tools/phylo_vendor (see NOTICE.md there).

suppressPackageStartupMessages(library(jsonlite))

argv_full <- commandArgs(trailingOnly = FALSE)
file_arg <- grep("^--file=", argv_full, value = TRUE)
script_path <- if (length(file_arg)) normalizePath(sub("^--file=", "", file_arg[1])) else normalizePath("tools/phylo_temporal_runner.R")
script_dir <- dirname(script_path)
default_vendor <- file.path(script_dir, "phylo_vendor")

parse_args <- function(args) {
  out <- list()
  i <- 1L
  while (i <= length(args)) {
    a <- args[i]
    if (startsWith(a, "--")) {
      key <- sub("^--", "", a)
      if (grepl("=", key, fixed = TRUE)) {
        kv <- strsplit(key, "=", fixed = TRUE)[[1]]
        out[[kv[1]]] <- paste(kv[-1], collapse = "=")
        i <- i + 1L
      } else if (i == length(args) || startsWith(args[i + 1L], "--")) {
        out[[key]] <- "1"
        i <- i + 1L
      } else {
        out[[key]] <- args[i + 1L]
        i <- i + 2L
      }
    } else {
      i <- i + 1L
    }
  }
  out
}

arg <- function(a, key, default = NULL) {
  v <- a[[key]]
  if (is.null(v)) default else v
}

write_json_out <- function(obj, path = "") {
  txt <- jsonlite::toJSON(obj, auto_unbox = TRUE, null = "null", na = "null",
                          digits = NA, pretty = TRUE)
  if (nzchar(path)) {
    dir.create(dirname(path), recursive = TRUE, showWarnings = FALSE)
    writeLines(txt, path, useBytes = TRUE)
  } else {
    cat(txt, "\n")
  }
  invisible(TRUE)
}

read_dates_tsv <- function(path) {
  df <- read.delim(path, header = FALSE, sep = "\t", stringsAsFactors = FALSE,
                   quote = "", comment.char = "")
  if (nrow(df) == 0) stop("dates file is empty")
  if (is.na(suppressWarnings(as.numeric(df[1, 2])))) df <- df[-1, , drop = FALSE]
  vals <- suppressWarnings(as.numeric(df[[2]]))
  setNames(vals, as.character(df[[1]]))
}

safe_num <- function(x) {
  if (is.null(x) || length(x) == 0) return(NA_real_)
  as.numeric(x[[1]])
}

# ---------------------------------------------------------------------------
# evolution: EvoTempo Mantel + RTT + DeepPoW Mode A
# ---------------------------------------------------------------------------
cmd_evolution <- function(a) {
  vendor <- arg(a, "vendor", Sys.getenv("PHYLO_VENDOR_DIR", default_vendor))
  tree_path <- arg(a, "tree", "")
  aln_path <- arg(a, "alignment", "")
  dates_path <- arg(a, "dates", "")
  timetree_path <- arg(a, "timetree", "")
  divtree_path <- arg(a, "divtree", "")
  rates_path <- arg(a, "rates", "")
  out_path <- arg(a, "out", "")
  pdf_path <- arg(a, "pdf", "")
  nreps <- max(10L, min(20000L, as.integer(arg(a, "nreps", "1000"))))
  rtt_nreps <- max(0L, min(20000L, as.integer(arg(a, "rtt-nreps", as.character(nreps)))))
  max_rate_q <- as.numeric(arg(a, "max-rate-q", "0.99"))
  min_time <- as.numeric(arg(a, "min-time", "0"))

  if (!nzchar(dates_path) || !file.exists(dates_path)) stop("dates file not found")
  use_aln <- nzchar(aln_path) && file.exists(aln_path)
  if (!use_aln && (!nzchar(tree_path) || !file.exists(tree_path))) stop("alignment or tree file not found")

  source(file.path(vendor, "EvoTempo", "R", "utils_temporal.R"))
  source(file.path(vendor, "DeepPoW", "code", "pow_modeling.R"))

  dates_all <- read_dates_tsv(dates_path)
  # EvoTempo Mantel/RTT use TN93 + NJ directly on the alignment when
  # available: TreeTime's divergence tree is clock-constrained (branch
  # lengths proportional to dated time), which would make RTT circular.
  parsed <- if (use_aln) {
    read_sequence_data(aln_path, "fasta", "_")
  } else {
    read_sequence_data(tree_path, "newick", "_")
  }
  phy <- parsed$phy
  g <- parsed$g

  keep <- phy$tip.label[phy$tip.label %in% names(dates_all)]
  keep <- keep[is.finite(dates_all[keep])]
  if (length(keep) < 3) stop("need at least 3 dated tips to run temporal analysis")
  if (length(keep) < length(phy$tip.label)) {
    phy <- ape::keep.tip(phy, keep)
    g <- g[phy$tip.label, phy$tip.label, drop = FALSE]
  }
  dates <- as.numeric(dates_all[phy$tip.label])

  res <- list(
    ok = TRUE,
    generated = format(Sys.time(), "%Y-%m-%dT%H:%M:%S%z"),
    n_tips = length(phy$tip.label),
    n_tips_total = length(parsed$names),
    mantel = NULL,
    rtt = NULL,
    deeppow = NULL,
    notes = c(
      "EvoTempo Mantel tests temporal-genetic association (confounding), not clock rate.",
      "DeepPoW Mode A here uses TreeTime branch rates (divergence length / years); BEAST relaxed-clock rates are preferred for definitive inference."
    )
  )

  mantel_plot <- NULL
  mantel <- tryCatch({
    set.seed(42)
    m <- run_mantel_from_data(phy, g, dates, nreps = nreps)
    mantel_plot <<- m$plot_data
    pts <- list()
    if (nrow(m$plot_data) > 0) {
      idx <- if (nrow(m$plot_data) <= 800) seq_len(nrow(m$plot_data)) else sample(seq_len(nrow(m$plot_data)), 800)
      idx <- sort(idx)
      pts <- lapply(idx, function(i) list(g = signif(m$plot_data$Genetic_Distance[i], 6),
                                           t = signif(m$plot_data$Temporal_Distance[i], 6)))
    }
    list(ok = TRUE, r = safe_num(m$r_value), p = safe_num(m$p_value),
         confounded = isTRUE(m$is_confounded), n_pairs = nrow(m$plot_data),
         n_tips = length(dates), nreps = nreps, points = pts,
         method = "EvoTempo Mantel test (Pearson r, one-sided permutation)")
  }, error = function(e) list(ok = FALSE, error = conditionMessage(e)))
  res$mantel <- mantel

  rtt_plot <- NULL
  rtt <- tryCatch({
    set.seed(42)
    r <- run_rtt_regression(phy, dates, stat = "nve-rms", reroot = TRUE)
    d <- as.numeric(r$df_plot$Distance)
    obs <- as.numeric(r$stats$r_value)
    pval <- NA_real_
    if (is.finite(obs) && rtt_nreps > 0) {
      set.seed(42)
      null_r <- numeric(rtt_nreps)
      for (i in seq_len(rtt_nreps)) null_r[i] <- cor(d, sample(dates))
      pval <- sum(abs(null_r) >= abs(obs), na.rm = TRUE) / rtt_nreps
    }
    rtt_plot <<- r$df_plot
    nrow_plot <- nrow(r$df_plot)
    idx <- if (nrow_plot <= 500) seq_len(nrow_plot) else sort(sample(seq_len(nrow_plot), 500))
    pts <- lapply(idx, function(i) list(date = round(as.numeric(r$df_plot$Date[i]), 4),
                                         dist = signif(as.numeric(r$df_plot$Distance[i]), 6)))
    list(ok = TRUE,
         r_value = safe_num(r$stats$r_value),
         r_squared = safe_num(r$stats$r_squared),
         clock_rate = safe_num(r$stats$clock_rate),
         tmrca = safe_num(r$stats$tmrca),
         rms = safe_num(r$stats$rms),
         p_value = pval,
         n_tips = length(dates), nreps = rtt_nreps, points = pts,
         method = "EvoTempo root-to-tip regression (root re-optimisation + permutation)")
  }, error = function(e) list(ok = FALSE, error = conditionMessage(e)))
  res$rtt <- rtt

  deeppow <- tryCatch({
    df <- NULL
    if (nzchar(rates_path) && file.exists(rates_path)) {
      br <- tryCatch(read.delim(rates_path, sep = "\t", stringsAsFactors = FALSE, check.names = FALSE),
                     error = function(e) NULL)
      if (!is.null(br) && all(c("branch_length_years", "rate") %in% names(br))) {
        df <- data.frame(branch.length = suppressWarnings(as.numeric(br$branch_length_years)),
                         rate = suppressWarnings(as.numeric(br$rate)))
      }
    }
    if (is.null(df) || nrow(df) == 0) {
      if (!nzchar(timetree_path) || !file.exists(timetree_path)) stop("timetree file is required for DeepPoW Mode A")
      if (!nzchar(divtree_path) || !file.exists(divtree_path)) {
        cand <- file.path(dirname(timetree_path), "treetime", "divergence_tree.nwk")
        if (file.exists(cand)) divtree_path <- cand
      }
      if (!nzchar(divtree_path) || !file.exists(divtree_path)) stop("divergence tree not found")
      tt <- ape::read.tree(timetree_path)
      dv <- ape::read.tree(divtree_path)
      if (length(tt$tip.label) != length(dv$tip.label) || !setequal(tt$tip.label, dv$tip.label)) {
        stop("timetree and divergence tree tip labels do not match")
      }
      tt <- ape::reorder.phylo(tt, "cladewise")
      dv <- ape::reorder.phylo(dv, "cladewise")
      if (nrow(tt$edge) != nrow(dv$edge) || !isTRUE(all.equal(tt$edge, dv$edge, check.attributes = FALSE))) {
        stop("timetree and divergence tree topologies do not match")
      }
      bl <- as.numeric(tt$edge.length)
      dl <- as.numeric(dv$edge.length)
      df <- data.frame(branch.length = bl, rate = dl / bl)
    }
    df <- df[is.finite(df$branch.length) & is.finite(df$rate) & df$branch.length > 0 & df$rate > 1e-12, , drop = FALSE]
    if (nrow(df) < 5) stop("fewer than 5 usable branches for DeepPoW Mode A")
    thr <- stats::quantile(df$rate, probs = max_rate_q, na.rm = TRUE)
    dff <- df[df$branch.length >= min_time & df$rate <= thr, , drop = FALSE]
    if (nrow(dff) < 5) stop("fewer than 5 branches after DeepPoW filtering")
    fit <- fit_pow_model(dff)
    rate_sd <- suppressWarnings(stats::sd(log(dff$rate)))
    if (is.null(fit) && is.finite(rate_sd) && rate_sd < 1e-6) {
      mu_const <- exp(mean(log(dff$rate)))
      pts0 <- lapply(seq_len(nrow(dff)), function(i) list(t = signif(log10(dff$branch.length[i]), 5),
                                                          r = signif(log10(dff$rate[i]), 5)))
      list(ok = TRUE,
           mode = "Mode A (TDRP diagnostics)",
           mu_0 = mu_const, mu_infty = mu_const, k = NA_real_,
           delta_aic = NA_real_, delta_bic = NA_real_,
           aic_pow = NA_real_, aic_const = NA_real_,
           bic_pow = NA_real_, bic_const = NA_real_,
           rss_pow = NA_real_, rss_const = NA_real_,
           n_branches = nrow(dff), n_branches_raw = nrow(df),
           robustness = list(ok = FALSE, lambda_shift = NA_real_),
           status = "amber",
           label = "Constant Rate / Degenerate Fit (No TDRP Signal Detectable)",
           message = "All branch rates are effectively equal (strict-clock TreeTime tree); the PoW decay model is not identifiable. Use a BEAST relaxed-clock tree for a meaningful Mode A test.",
           points = pts0, curve = list(),
           source = if (nzchar(rates_path) && file.exists(rates_path)) "TreeTime branch_rates.tsv" else "TreeTime timetree + divergence tree")
    } else {
      if (is.null(fit)) stop("DeepPoW Mode A model fitting failed to converge")
      co <- coef(fit)
      mu0 <- as.numeric(co["mu_0"]); muinf <- as.numeric(co["mu_infty"]); lam <- as.numeric(co["lambda"])
      cmp <- compare_models(dff, fit)
      row_pow <- cmp[cmp$Model == "PoW Model (TDRP)", , drop = FALSE][1, ]
      row_con <- cmp[cmp$Model != "PoW Model (TDRP)", , drop = FALSE][1, ]
      delta_aic <- as.numeric(row_pow$Delta_AIC)
      delta_bic <- as.numeric(row_pow$Delta_BIC)
      rob <- tryCatch(robustness_pow_model(dff, trim_quantile = 0.05), error = function(e) NULL)
      shift <- if (!is.null(rob) && !is.null(rob$lambda_shift)) as.numeric(rob$lambda_shift) else NA_real_

      status <- "green"; label <- "Tree Calibration (PoW Supported)"
      message_txt <- "A robust TDRP pattern consistent with time-dependent rate decay was detected."
      if (is.finite(lam) && lam > 150) {
        status <- "red"; label <- "Ultra-Rapid Decay Detected (k > 150)"
        message_txt <- "Estimated k is extremely high; this may be a fitting artifact (e.g. ultra-dense sampling). Calibration is not recommended."
      } else if (!is.null(rob) && (is.na(shift) || shift >= 1.0)) {
        status <- "red"; label <- "Methodological Calibration Vetoed (Potential Fitting Artifact)"
        message_txt <- "Robustness check failed or the TDRP signal is unstable; standard Mode B calibration is strongly discouraged."
      } else if (is.na(lam) || lam <= 1.01e-4 || is.na(mu0) || is.na(muinf) || mu0 <= muinf) {
        status <- "amber"; label <- "Signal Muffled on Summary Tree (Flat/Inverse Trajectory)"
        message_txt <- "No clear decay pattern on this summary tree; proceed to Mode B only cautiously if at all."
      } else if (is.na(delta_bic) || delta_bic > 0) {
        status <- "amber"; label <- "Constant Rate Favored (No TDRP Signal Supported)"
        message_txt <- "The constant-rate model fits better (Delta BIC > 0); Mode B calibration is not statistically justified."
      } else if (!is.null(rob) && !is.na(shift) && shift > 0.2) {
        status <- "amber"; label <- "Calibration Permitted (Proceed with Caution)"
        message_txt <- "The fit is moderately sensitive to outliers; inspect branches before Mode B."
      }

      t_min <- max(min(dff$branch.length, na.rm = TRUE), 1e-5)
      t_max <- max(dff$branch.length, na.rm = TRUE)
      t_seq <- exp(seq(log(t_min), log(t_max), length.out = 100))
      pred <- tryCatch(predict_pow_with_ci(fit, t_seq), error = function(e) NULL)
      pts <- lapply(seq_len(nrow(dff)), function(i) list(t = signif(log10(dff$branch.length[i]), 5),
                                                          r = signif(log10(dff$rate[i]), 5)))
      curve <- list()
      if (!is.null(pred)) {
        curve <- lapply(seq_len(nrow(pred)), function(i) list(
          t = signif(log10(pred$branch.length[i]), 5),
          pred = signif(log10(pred$rate_pred[i]), 5),
          lo = signif(log10(pred$lower_ci[i]), 5),
          hi = signif(log10(pred$upper_ci[i]), 5)))
      }
      rob_out <- list(ok = !is.null(rob), lambda_shift = shift)
      if (!is.null(rob)) {
        cf <- as.numeric(coef(rob$full_fit))
        rob_out$full <- list(mu_0 = cf[1], mu_infty = cf[2], k = cf[3])
        if (!is.null(rob$trimmed_fit)) {
          ct <- as.numeric(coef(rob$trimmed_fit))
          rob_out$trimmed <- list(mu_0 = ct[1], mu_infty = ct[2], k = ct[3])
        }
      }
      list(ok = TRUE,
           mode = "Mode A (TDRP diagnostics)",
           mu_0 = mu0, mu_infty = muinf, k = lam,
           delta_aic = delta_aic, delta_bic = delta_bic,
           aic_pow = as.numeric(row_pow$AIC), aic_const = as.numeric(row_con$AIC),
           bic_pow = as.numeric(row_pow$BIC), bic_const = as.numeric(row_con$BIC),
           rss_pow = as.numeric(row_pow$RSS), rss_const = as.numeric(row_con$RSS),
           n_branches = nrow(dff), n_branches_raw = nrow(df),
           robustness = rob_out,
           status = status, label = label, message = message_txt,
           points = pts, curve = curve,
           source = if (nzchar(rates_path) && file.exists(rates_path)) "TreeTime branch_rates.tsv" else "TreeTime timetree + divergence tree")
    }
  }, error = function(e) list(ok = FALSE, error = conditionMessage(e)))
  res$deeppow <- deeppow

  if (nzchar(pdf_path)) {
    tryCatch({
      dir.create(dirname(pdf_path), recursive = TRUE, showWarnings = FALSE)
      grDevices::pdf(pdf_path, width = 13, height = 4.2)
      graphics::par(mfrow = c(1, 3), mar = c(4, 4, 2.5, 1))
      if (isTRUE(mantel$ok) && !is.null(mantel_plot) && nrow(mantel_plot) > 0) {
        plot(mantel_plot$Genetic_Distance, mantel_plot$Temporal_Distance,
             pch = 16, col = grDevices::rgb(44/255, 62/255, 80/255, 0.35),
             xlab = "Genetic distance", ylab = "Temporal distance",
             main = sprintf("EvoTempo Mantel r=%.3f p=%.4f", mantel$r, mantel$p))
        graphics::abline(stats::lm(Temporal_Distance ~ Genetic_Distance, data = mantel_plot), col = "#D9534F", lwd = 2)
      } else {
        plot.new(); title("Mantel: not available")
      }
      if (isTRUE(rtt$ok) && !is.null(rtt_plot) && nrow(rtt_plot) > 0) {
        plot(rtt_plot$Date, rtt_plot$Distance, pch = 16,
             col = grDevices::rgb(44/255, 62/255, 80/255, 0.5),
             xlab = "Sampling date (decimal year)", ylab = "Root-to-tip distance",
             main = sprintf("EvoTempo RTT R2=%.3f", rtt$r_squared))
        graphics::abline(stats::lm(Distance ~ Date, data = rtt_plot), col = "#D9534F", lwd = 2)
      } else {
        plot.new(); title("RTT: not available")
      }
      if (isTRUE(deeppow$ok)) {
        xs <- vapply(deeppow$points, function(p) p$t, numeric(1))
        ys <- vapply(deeppow$points, function(p) p$r, numeric(1))
        plot(xs, ys, pch = 16, col = grDevices::rgb(44/255, 62/255, 80/255, 0.5),
             xlab = "log10(branch length, years)", ylab = "log10(rate, subs/site/yr)",
             main = sprintf("DeepPoW Mode A k=%.3g", deeppow$k))
        if (length(deeppow$curve) > 0) {
          cx <- vapply(deeppow$curve, function(p) p$t, numeric(1))
          cy <- vapply(deeppow$curve, function(p) p$pred, numeric(1))
          graphics::lines(cx, cy, col = "#D9534F", lwd = 2.5)
        }
      } else {
        plot.new(); title("DeepPoW Mode A: not available")
      }
      grDevices::dev.off()
      res$pdf = basename(pdf_path)
    }, error = function(e) {
      try(grDevices::dev.off(), silent = TRUE)
      res$pdf_error <<- conditionMessage(e)
    })
  }

  write_json_out(res, out_path)
}

# ---------------------------------------------------------------------------
# modeb: DeepPoW Mode B posterior-ensemble calibration
# ---------------------------------------------------------------------------
cmd_modeb <- function(a) {
  vendor <- arg(a, "vendor", Sys.getenv("PHYLO_VENDOR_DIR", default_vendor))
  rate_log <- arg(a, "rate-log", "")
  trees_path <- arg(a, "trees", "")
  hky_log <- arg(a, "hky-log", "")
  sub_model <- toupper(arg(a, "sub-model", "HKY"))
  mu_max <- as.numeric(arg(a, "mumax", "0.0365"))
  sample_size <- as.integer(arg(a, "sample-size", "50"))
  seed <- as.integer(arg(a, "seed", "42"))
  cores <- as.integer(arg(a, "cores", "2"))
  outdir <- arg(a, "outdir", "")
  out_path <- arg(a, "out", "")

  result <- list(ok = FALSE)
  tryCatch({
    if (!nzchar(rate_log) || !file.exists(rate_log)) stop("rate log file is required")
    if (!nzchar(trees_path) || !file.exists(trees_path)) stop("posterior trees file is required")
    if (sub_model == "HKY" && (!nzchar(hky_log) || !file.exists(hky_log))) stop("HKY log file is required for HKY85")
    if (!is.finite(mu_max) || mu_max <= 0) stop("muMax must be positive")
    sample_size <- max(10L, min(200L, sample_size))
    cores <- max(1L, min(4L, cores))
    nuc <- max(10L, min(200L, sample_size))
    dir.create(outdir, recursive = TRUE, showWarnings = FALSE)
    source(file.path(vendor, "DeepPoW", "code", "pow_multitree.R"))
    Sys.setenv(DEEPPOW_CORES = as.character(cores))
    # DeepPoW expects tree lines to start with "tree"; accept NEXUS files
    # written by ape::write.nexus (indented "TREE ...") by normalising them.
    tlines <- readLines(trees_path, warn = FALSE)
    tmp_trees <- trees_path
    if (is.na(grep("^tree", tlines, ignore.case = TRUE)[1])) {
      fixed <- sub("^[[:space:]]+tree", "tree", tlines, ignore.case = TRUE)
      if (!is.na(grep("^tree", fixed, ignore.case = TRUE)[1])) {
        tmp_trees <- tempfile(fileext = ".trees")
        writeLines(fixed, tmp_trees)
      }
    }
    set.seed(seed)
    t0 <- Sys.time()
    tr <- pow_transform(
      rate_log_path = rate_log,
      trees_path = tmp_trees,
      hky_log_path = if (nzchar(hky_log)) hky_log else NULL,
      muMax_val = mu_max,
      sample_size = sample_size,
      sub_model = sub_model
    )
    elapsed <- as.numeric(difftime(Sys.time(), t0, units = "secs"))
    nx <- file.path(outdir, "calibrated_trees.nexus")
    wrote <- tryCatch({ ape::write.nexus(tr, file = nx); TRUE }, error = function(e) FALSE)
    if (!wrote) {
      nx <- file.path(outdir, "calibrated_trees.nwk")
      writeLines(ape::write.tree(tr), nx)
    }
    tv <- file.path(outdir, "calibrated_trees.trees")
    writeLines(ape::write.tree(tr), tv)
    result <- list(
      ok = TRUE,
      mode = "Mode B (posterior ensemble PoW calibration)",
      n_trees = length(tr),
      sample_size = sample_size,
      sub_model = sub_model,
      mu_max = mu_max,
      seed = seed,
      cores = cores,
      elapsed_sec = round(elapsed, 2),
      trees_file = basename(nx),
      trees_newick = basename(tv),
      message = "PoW-calibrated posterior ensemble generated. Interpret with upstream convergence/sampling caveats."
    )
  }, error = function(e) {
    result <<- list(ok = FALSE, error = conditionMessage(e))
  })
  write_json_out(result, out_path); invisible(TRUE)
}

# ---------------------------------------------------------------------------
# drt: EvoTempo date-randomisation XML generator
# ---------------------------------------------------------------------------
cmd_drt <- function(a) {
  vendor <- arg(a, "vendor", Sys.getenv("PHYLO_VENDOR_DIR", default_vendor))
  xml_path <- arg(a, "xml", "")
  outdir <- arg(a, "outdir", "")
  prefix <- arg(a, "prefix", "DRT")
  nreps <- as.integer(arg(a, "nreps", "20"))
  cluster_csv <- arg(a, "clusters-csv", "")
  cluster_method <- arg(a, "cluster-method", "murray")
  out_path <- arg(a, "out", "")

  result <- list(ok = FALSE)
  tryCatch({
    if (!nzchar(xml_path) || !file.exists(xml_path)) stop("XML file is required")
    if (!nzchar(outdir)) stop("outdir is required")
    nreps <- max(1L, min(100L, nreps))
    prefix <- gsub("[^A-Za-z0-9_.-]", "_", prefix)
    if (!nzchar(prefix)) prefix <- "DRT"
    source(file.path(vendor, "EvoTempo", "R", "utils_xml.R"))
    lines <- readLines(xml_path, warn = FALSE)
    is_b2 <- any(grepl("<trait.*traitname=\"date(-forward)?\"", lines))
    is_b1 <- any(grepl("<date value=", lines))
    if (!is_b1 && !is_b2) stop("Unrecognized BEAST XML: neither BEAST 1 '<date value=...>' nor BEAST 2 '<trait traitname=\"date\">' tags found")
    use_clusters <- FALSE
    clusters <- NULL
    if (nzchar(cluster_csv) && file.exists(cluster_csv)) {
      cl <- read.csv(cluster_csv, stringsAsFactors = FALSE, check.names = FALSE)
      low <- tolower(names(cl))
      pick <- function(cands) {
        hit <- match(cands, low)
        if (all(is.na(hit))) NULL else names(cl)[which(!is.na(hit))[1]]
      }
      tax_col <- pick(c("taxon_id", "taxon", "taxa", "name", "id", "accession"))
      cl_col <- pick(c("cluster", "group", "clade"))
      if (is.null(tax_col) || is.null(cl_col)) stop("clusters CSV needs a taxon column and a cluster column")
      taxa_cl <- setNames(as.character(cl[[cl_col]]), as.character(cl[[tax_col]]))
      if (is_b2) {
        tl <- lines[grep("<trait.*traitname=\"date(-forward)?\"", lines)[1]]
        value_str <- sub(".*value=\"([^\"]+)\".*", "\\1", tl)
        pairs <- trimws(strsplit(value_str, ",")[[1]])
        taxa_names <- sapply(strsplit(pairs, "="), `[`, 1)
      } else {
        dl <- grep("<date value=", lines)
        taxa_names <- character(length(dl))
        for (j in seq_along(dl)) {
          found <- FALSE
          k <- dl[j] - 1L
          lo <- max(1L, dl[j] - 8L)
          while (k >= lo) {
            if (grepl("<taxon id=", lines[k])) {
              taxa_names[j] <- sub(".*<taxon id=\"([^\"]+)\".*", "\\1", lines[k])
              found <- TRUE; break
            }
            k <- k - 1L
          }
          if (!found) stop("could not read taxon names from BEAST 1 XML")
        }
      }
      clusters <- unname(taxa_cl[taxa_names])
      if (length(clusters) != length(taxa_names) || any(is.na(clusters)) || any(!nzchar(trimws(clusters)))) {
        stop("clusters CSV does not cover every taxon in the XML")
      }
      use_clusters <- TRUE
      cluster_method <- match.arg(cluster_method, c("murray", "tipdatingbeast"))
    }
    dir.create(outdir, recursive = TRUE, showWarnings = FALSE)
    set.seed(42)
    generate_randomized_xmls(
      xml_path = xml_path, out_dir = outdir, base_name = prefix,
      nreps = nreps, use_clusters = use_clusters, clusters = clusters,
      cluster_method = cluster_method
    )
    files <- sort(list.files(outdir, pattern = "\\.xml$"))
    result <- list(
      ok = TRUE,
      n_reps = length(files),
      nreps_requested = nreps,
      prefix = prefix,
      format = if (is_b2) "beast2" else "beast1",
      use_clusters = use_clusters,
      cluster_method = if (use_clusters) cluster_method else "none",
      files = files,
      message = "Randomised BEAST XML replicates generated; run them externally with BEAST to complete the DRT."
    )
  }, error = function(e) result <<- list(ok = FALSE, error = conditionMessage(e)))
  write_json_out(result, out_path); invisible(TRUE)
}

main <- function() {
  args <- commandArgs(trailingOnly = TRUE)
  if (length(args) < 1) stop("usage: phylo_temporal_runner.R <evolution|modeb|drt> [--key value ...]")
  cmd <- args[1]
  a <- parse_args(args[-1])
  if (cmd == "evolution") {
    cmd_evolution(a)
  } else if (cmd == "modeb") {
    cmd_modeb(a)
  } else if (cmd == "drt") {
    cmd_drt(a)
  } else {
    stop(paste("unknown subcommand:", cmd))
  }
}

main()
