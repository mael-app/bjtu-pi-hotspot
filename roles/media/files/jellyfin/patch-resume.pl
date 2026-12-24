#!/usr/bin/perl
# Play on a series or a season starts the right episode, but always at 0:00:
# the web client passes the position of the poster, not of the episode. This
# makes it resume the episode where it was left (shuffle still starts at 0).
#
# Usage: patch-resume.pl <jellyfin-web directory>
# Fails, without writing anything, unless the code is found exactly once. If
# an update breaks it: check whether Jellyfin fixed this itself (then use the
# official image again), else adapt the pattern.
use strict;
use warnings;

my $dir = shift or die "usage: $0 <jellyfin-web directory>\n";

sub slurp {
    my ($path) = @_;
    open my $fh, '<:raw', $path or die "$path: $!\n";
    local $/;
    return scalar <$fh>;
}

sub spew {
    my ($path, $text) = @_;
    open my $fh, '>:raw', $path or die "$path: $!\n";
    print {$fh} $text;
    close $fh or die "$path: $!\n";
}

my $bundle = "$dir/main.jellyfin.bundle.js";
my $index  = "$dir/index.html";
my $js     = slurp($bundle);
my $html   = slurp($index);

# Minified names change between versions: they are captured, not hard-coded.
# $2 = episodes of the series, $3 = play options. The "||...||0" part only
# exists for series and seasons: playing one episode is left alone, so that
# "Play from beginning" keeps working.
my $id    = qr/[A-Za-z_\$][\w\$]*/;
my $found = $js =~ s{
    (\b($id)\.StartIndex=\2\.StartIndex\|\|$id\|\|0;(?:case\s\d+:)?(?:return\s)?
    ($id)\.startIndex=\2\.StartIndex,)
}{$1$3.shuffle||$3.startPositionTicks||($3.startPositionTicks=(($2.Items[$2.StartIndex]||{}).UserData||{}).PlaybackPositionTicks||0),}gx;
$found ||= 0;
die "patch-resume: expected 1 match in main.jellyfin.bundle.js, found $found\n"
    unless $found == 1;

# New URL for the bundle: browsers do not keep the unpatched one in cache.
$html =~ s/(main\.jellyfin\.bundle\.js\?\w+)/$1-resume/g
    or die "patch-resume: main.jellyfin.bundle.js not found in index.html\n";

spew($bundle, $js);
spew($index, $html);
print "patch-resume: applied\n";
