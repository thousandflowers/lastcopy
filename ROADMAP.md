# Roadmap

These are ideas, not promises, and none of them has a date. What is already done is in the [changelog](CHANGELOG.md).

If one of these would help you, or you know why it would not work, [open an issue](https://github.com/thousandflowers/lastcopy/issues). That matters most for the ideas for researchers, which are still guesses.

## Next

Useful on their own, without waiting for anyone else.

- **Keep a whole list.** Today Lastcopy takes only the rare archives of a source. Each source would get a choice: only the ones in danger, or all of them. With the whole list, archives with many copies are kept too, always within the space you gave. If they do not all fit, the rarest come first.
- **Bring your own list.** Today you can paste the link of an Academic Torrents collection or a SciOp dataset. You could also paste magnet links, or give the address of a list that Lastcopy checks for changes. You choose what is in it, so the page must say clearly that you answer for its content.
- **Try a real USB disk on a Raspberry Pi.** Reading disks you already have was only tried with emulated ones.

## For researchers, to check with them first

Before building any of these, we want to hear from people who work with data.

- **Publish a dataset in a few clicks.** Choose a folder, add a description, a licence and how to cite it. Lastcopy makes the torrent and starts sharing it. Only for open data, with a clear warning: what has been shared cannot be taken back, so no patient data and nothing confidential.
- **Know if your data is safe.** An alert when a dataset you published has few copies left, and a report with the number of copies and the date of the last check. Lastcopy already counts copies, sends alerts and checks its own files.
- **Labs that keep each other's data.** A few groups agree, and each keeps a copy of the others' open data. Three labs are enough, no crowd needed.
- **Find data that has disappeared.** Paste the DOI of a paper or a dataset whose link is dead, and Lastcopy looks for a copy that is still shared. It only works if the torrent mentions that DOI.
- **Requests for help.** A bit like Folding@home, with disk space instead of computing power. A group asks for copies of an open dataset: what it is, why it matters, how many copies, until when. You choose the fields or institutions you care about, or help whoever needs it most. When a request has enough copies, the others move on to the next one.
  - A request could start on the day a dataset is published, so that it never depends on a single computer.
  - Someone must check that a request is real and the data is open. It could begin as a public list on GitHub, approved by hand, with no server to run.
  - Similar projects came before: [Storage@home](https://cs.stanford.edu/people/beberg/Storage@home2007.pdf) (2007) and [BitTorious Volunteer](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC4634576/) (2015). We should learn what happened to them first.

## Smaller ideas

- **A curated collection** of rare open data that is hard to create again, by theme, starting with medicine. Anyone could follow it.
- **Order by citations,** to put the data that other research relies on first.

## Decided against

- **Choosing by distance.** Sharing from nearby helps little, because the limit is usually the upload speed at home, and copies far apart are safer. Lastcopy helps by interest and by need, and does not look at where you are.
- **Showing who looks for what.** It could reveal research that is not published yet. Only what a group asks for openly would be visible.
