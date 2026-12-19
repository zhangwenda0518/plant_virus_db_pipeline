# Extract botanical expert ranges from the original Recocrop data, without modifying the RDS.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==2)
x <- readRDS(args[1])
fields <- c('CODE','SCIENTNAME','TMIN','TOPMN','TOPMX','TMAX','RMIN','ROPMN','ROPMX','RMAX','PHMIN','PHOPMN','PHOPMX','PHMAX')
stopifnot(all(fields %in% names(x)))
write.table(x[,fields], args[2], row.names=FALSE, sep='\t',fileEncoding='UTF-8', quote=TRUE, qmethod='double')
