function bs(graph_entities, mynl){
    var _self = this;
    _self.graph_entities = graph_entities;
    _self.mynl = mynl
    _self.bubbles = [];

    let erSearchTimer;
    let latestErSearchTimer;
    let doneSearchInterval=1000;

    $("#er-search-input").on("input", function() {
        clearTimeout(erSearchTimer);
        erSearchTimer = setTimeout(()=>{
            if(latestErSearchTimer == erSearchTimer){
                _self.updateSuggestions($(this).val());
            }else{
                console.log(`latestErSearchTimer: ${latestErSearchTimer}; erSearchTimer: ${erSearchTimer}`);
            }
        }, doneSearchInterval)
        latestErSearchTimer = erSearchTimer;
    });
    
    $("#er-search-input").on("blur", function() {
        setTimeout(function() {
            $("#er-suggestions").hide();
        }, 1000);
    });
        
    $("#er-search-input").on("keypress", function(event) {
        if (event.which === 13) {
            if($("#er-suggestions").children().length > 0){
                $($("#er-suggestions").children()[0]).click();
            }
            else if($(this).val() !== ""){
                _self.createBubble({name: $(this).val(), type: "Unknown"});
                $(this).val("");
            }
            $("#er-suggestions").hide();
        }
    });
}

bs.prototype.emptyBubblesArray = function(){
    var _self = this;
    _self.bubbles = [];
    $("#er-bubbles").children().remove();
}

bs.prototype.triggerSearch = function(currentBubbles){
    var _self = this;
    _self.mynl.highlightEntities(currentBubbles);
}

bs.prototype.createBubble = function(entity){
    var _self = this;
    const bubble = $("<div>").addClass("er-bubble");
    bubble.text(entity.entity);
    const closeButton = $("<span style='padding: 5px; cursor: pointer'>").addClass("close-button").html("&#x2716;");
    bubble.append(closeButton);
    $("#er-bubbles").append(bubble);
    _self.bubbles.push({ entity_id: entity.entity_id, entity_cluster_id: entity.entity_cluster_id,name: entity.entity, type: getSubstringAfterFirstSpace(entity.entity) });
    closeButton.click(function(){
        _self.bubbles = _self.bubbles.filter(b=>b.entity_id!=entity.entity_id);
        bubble.remove();
        _self.triggerSearch(_self.bubbles);
    });
    _self.triggerSearch(_self.bubbles);
}

bs.prototype.updateSuggestions = function(query){
    var _self = this;
    const filteredEntities = _self.graph_entities.filter(entity =>
        entity.entity.toLowerCase().includes(query.toLowerCase())
    );

    $("#er-suggestions").empty();
    if (query && filteredEntities.length > 0) {
        filteredEntities.forEach(entity => {
            const suggestion = $("<div>")
                .addClass("er-suggestion")
                .text(entity.entity)
                .data("entity", entity)
                .click(function() {
                _self.createBubble($(this).data("entity"));
                $("#er-search-input").val("");
                $("#er-suggestions").hide();
                });
            $("#er-suggestions").append(suggestion);
        });
        $("#er-suggestions").show();
    } else {
        $("#er-suggestions").hide();
    }
}