// use/sell posibilities
document.querySelectorAll("form.rm-relitems-form").forEach(form => form.addEventListener("change", function(e) {
    const disabled = ![...form.rel_pk].filter(pk => pk.checked).length
    form.use.disabled = disabled;
    form.sell.disabled = disabled;
}));

const sortables = [...document.querySelectorAll("#form ul.list")].map(el =>
        new Sortable(el, {
            selectedClass: "sortable-selected", // Class name for selected item
            group: "shared",
            multiDrag: true, // Enable the plugin
	        avoidImplicitDeselect: false, // true - if you don't want to deselect items on outside click

            // Called when an item is selected
            onSelect(evt) {
                evt.item.classList.add("sortable-drag-selected");
            },
            
            // Called when an item is deselected
            onDeselect(evt) {
                evt.item.classList.remove("sortable-drag-selected");
            },
            
            // Called immediately when drag starts
            onStart(evt) {
                const items = evt.items.length ? evt.items : [evt.item];
                items.forEach(item => {
                    item.classList.add("sortable-drag-selected");
                });
            },

            // Called when drag is over/on drop of one or multiple items
            onEnd(evt) {  
                // With MultiDrag, evt.items holds the selection. For a single, unselected drag it's empty.  
                const items = evt.items.length ? evt.items : [evt.item];
                items.forEach(item => {
                    Sortable.utils.deselect(item);
                    item.classList.remove("sortable-drag-selected");
                });
            },
        })
    );

document.querySelector("#form").addEventListener("submit", function(e) {
    sortables.forEach(sortable => {
        const location = [...sortable.el.classList].find(cls => /^list--/.test(cls)).split("--")[1];
        this[location].value = sortable.toArray();
    });
});