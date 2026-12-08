# gisc4317_whiskipedia


# SQLite3 and asyncio
  Python libs required
    - sqlite3
    - asyncio
    - requests

import the python file and you can use the methods with asyncio.run(*method name*)
  this makes these methods asynchronous, which helps our app not slow down when trying to do a bunch of database operations

rn the insert and update methods require you to provide all of the fields or it won't work, I'll update that later
there's also not sufficient error checking, but that's another later fix and it shouldn't matter for the demo

see [asyncio python documentation](https://docs.python.org/3/library/asyncio.html)
see also [sqlite3 python documentation](https://docs.python.org/3/library/sqlite3.html)



## sql json columns
  These columns are jsons in the database, stored as text values. when placing one into the db, running json_valid() on it to check that it's a valid json. You may receive errors from this if you're not passing a valid json
  The structures below them are just examples/suggestions, no need to follow them exactly

- instructions
  {["mix in bowl", "preheat oven", "butter cake pan", "pour into cake pan", "bake at 350 for 15 minutes"]}

- ingredients
{[
  ["eggs", 2],
  ["milk", 2, "cups"],
  ["flour", 2, "cups"],
  ["salt", 5, "tablespoons"],
]}

- nutrition_info
{
  "calories": 320,
  "serving size": [2, "loaves"],
  "protein": [5, "grams"],
  "fiber": [1, "gram"],
}