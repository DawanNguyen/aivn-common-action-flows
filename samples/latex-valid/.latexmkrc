# Topic-style latexmk configuration for samples/latex-valid.
use Cwd qw(getcwd);
use File::Basename qw(dirname);
use Config;

my $repo_root = getcwd();
while (!-d "$repo_root/samples/shared/latex") {
    my $parent = dirname($repo_root);
    die "Cannot locate samples/shared/latex from current directory\n" if $parent eq $repo_root;
    $repo_root = $parent;
}
my $sep = $Config{path_sep};
$ENV{'TEXINPUTS'} = "$repo_root/samples/shared/latex//" . $sep
    . ($ENV{'TEXINPUTS'} // '') . $sep;

$pdf_mode = 1;
$out_dir = "$repo_root/build/sample-valid";
$aux_dir = $out_dir;
$pdflatex = 'pdflatex -synctex=1 -interaction=nonstopmode -halt-on-error -file-line-error %O %S';
$biber = 'biber --input-directory="' . $out_dir . '" --output-directory="' . $out_dir . '" %O %R';
