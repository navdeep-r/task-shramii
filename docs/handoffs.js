// Select the Mongo database named for the campaign first.
db.call_runs.find({"handoffs.0": {$exists: true}}, {visit: 1, handoffs: 1, decisions: 1})
