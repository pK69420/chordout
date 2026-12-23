const search = document.getElementById("search");
const plain = text => text.normalize("NFKC").toLowerCase().trim();
function filter() {
  const rows = [...document.querySelectorAll("#songs > li")];     // the app adds some
  const wanted = plain(search.value), all = `${rows.length} ${rows.length === 1 ? "song" : "songs"}`;
  let found = 0;
  for (const row of rows) {
    row.hidden = !plain(row.querySelector("h2").textContent).includes(wanted);
    if (!row.hidden) found++;
  }
  document.getElementById("count").textContent =
    !wanted ? all : found ? `${found} of ${all}` : "No song has that in its title";
}
search.addEventListener("input", filter);
addEventListener("pageshow", filter);     // coming back, the browser may fill in the last search
filter();
