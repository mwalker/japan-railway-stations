-- For Datasette Lite: a view of every HARD OFF group shop in Japan with its
-- nearest railway station and how far away it is, in bands of 400 m.
-- Load it with ?sql= before the stations and hardoff-shops JSON (?json=):
-- Datasette Lite runs it first, and SQLite lets a view name tables that
-- don't exist yet.
--
-- Stations and shops are put in grid cells of 0.025° (at least 1.75 km
-- across, even in the north of Hokkaido), and each shop is compared only
-- with stations in its cell and the eight around it, which finds every
-- station within 1,600 m. The join on cells is an equality, so SQLite
-- builds an index for it, which keeps the view quick enough for facets.
-- (It does so only if cells is materialized: inlined, the cell is an
-- expression on stations, and SQLite scans every station for each shop.)
-- Distances are on a flat projection, close enough over 2 km.
--
-- access is the shop's own directions, which usually name the station the
-- shop considers nearest: within 400 m, 121 of 130 shops name the one
-- found here. The rest mostly name a bigger station a little further
-- off (JR松山駅 for a shop nearer the 宮田町 tram stop).
create view if not exists hardoff_near_stations as
with offsets(dy, dx) as (
  values (-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 0), (0, 1), (1, -1), (1, 0), (1, 1)
),
cells as materialized (
  select station_id, name, name_romaji, companies, lines, lat, lng,
    cast(lat / 0.025 as integer) as cy, cast(lng / 0.025 as integer) as cx
  from stations
),
shops as (
  select * from [hardoff-shops] where domestic and lat is not null
),
nearby as (
  select h.shop_id, c.station_id,
    111195 * sqrt(
      (h.lat - c.lat) * (h.lat - c.lat)
      + (h.lng - c.lng) * cos(radians(h.lat)) * (h.lng - c.lng) * cos(radians(h.lat))
    ) as distance
  from shops h, offsets o
  join cells c on c.cy = cast(h.lat / 0.025 as integer) + o.dy
    and c.cx = cast(h.lng / 0.025 as integer) + o.dx
),
nearest as (
  select shop_id, station_id, distance,
    row_number() over (partition by shop_id order by distance) as rank
  from nearby
  where distance <= 1600
)
select
  h.shop_id, h.name, h.brand, h.prefecture, h.address,
  case
    when n.distance is null then '1600+'
    when n.distance < 400 then '0-400'
    when n.distance < 800 then '400-800'
    when n.distance < 1200 then '800-1200'
    else '1200-1600'
  end as band,
  cast(round(n.distance) as integer) as distance_m,
  c.name as station, c.name_romaji as station_romaji,
  c.companies as station_companies, c.lines as station_lines,
  h.access, h.lat, h.lng, h.url,
  -- For datasette-geojson-map, which draws each row's geometry, as a pin
  -- in its marker-color: green for the nearest band to red for 1600+.
  json_object('type', 'Point', 'coordinates', json_array(h.lng, h.lat)) as geometry,
  case
    when n.distance is null then '#d7191c'
    when n.distance < 400 then '#1a9641'
    when n.distance < 800 then '#77c043'
    when n.distance < 1200 then '#f2c12e'
    else '#f07c22'
  end as [marker-color]
from shops h
left join nearest n on n.shop_id = h.shop_id and n.rank = 1
left join cells c on c.station_id = n.station_id;
