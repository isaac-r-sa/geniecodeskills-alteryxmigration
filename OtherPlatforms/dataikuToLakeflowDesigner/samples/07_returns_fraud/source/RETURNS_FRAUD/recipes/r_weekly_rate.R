# R recipe: weekly distinct returns, weeks start Monday
library(dataiku)
df <- dkuReadDataset("returns_scored", "R")
df$week_start <- as.Date(cut(as.Date(df$return_day), "week"))
out <- aggregate(return_id ~ week_start, data = unique(df[, c("return_id", "week_start")]), FUN = length)
names(out)[2] <- "returns_n"
dkuWriteDataset(out, "weekly_return_rate", "R")
