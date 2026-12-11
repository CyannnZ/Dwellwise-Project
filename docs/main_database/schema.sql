-- Main warehouse schema snapshot; data built by data_pipeline.rebuild
CREATE TABLE build_metadata(key TEXT PRIMARY KEY,value TEXT);

CREATE TABLE document_chunks(chunk_id TEXT PRIMARY KEY,document_id TEXT,source_id TEXT,city TEXT,
      title TEXT,url TEXT,retrieved_at TEXT,text TEXT);

CREATE VIRTUAL TABLE document_search USING fts5(chunk_id UNINDEXED,city UNINDEXED,text);

CREATE TABLE documents(document_id TEXT PRIMARY KEY,source_id TEXT,city TEXT,title TEXT,url TEXT,
      retrieved_at TEXT,content_sha256 TEXT,text TEXT);

CREATE TABLE gtfs_agency(feed_id TEXT,"agency_id" TEXT,"agency_name" TEXT,"agency_url" TEXT,"agency_timezone" TEXT,"agency_lang" TEXT);

CREATE TABLE gtfs_calendar(feed_id TEXT,"service_id" TEXT,"monday" TEXT,"tuesday" TEXT,"wednesday" TEXT,"thursday" TEXT,"friday" TEXT,"saturday" TEXT,"sunday" TEXT,"start_date" TEXT,"end_date" TEXT);

CREATE TABLE gtfs_calendar_dates(feed_id TEXT,"service_id" TEXT,"date" TEXT,"exception_type" TEXT);

CREATE TABLE gtfs_feed_info(feed_id TEXT,"feed_publisher_name" TEXT,"feed_publisher_url" TEXT,"feed_lang" TEXT,"feed_start_date" TEXT,"feed_end_date" TEXT,"feed_version" TEXT);

CREATE TABLE gtfs_frequencies(feed_id TEXT,"trip_id" TEXT,"start_time" TEXT,"end_time" TEXT,"headway_secs" TEXT,"exact_times" TEXT);

CREATE TABLE gtfs_routes(feed_id TEXT,"route_id" TEXT,"agency_id" TEXT,"route_short_name" TEXT,"route_long_name" TEXT,"route_type" TEXT);

CREATE TABLE gtfs_stop_times(feed_id TEXT,"trip_id" TEXT,"arrival_time" TEXT,"departure_time" TEXT,"stop_id" TEXT,"stop_sequence" TEXT,"pickup_type" TEXT,"drop_off_type" TEXT);

CREATE TABLE gtfs_stops(feed_id TEXT,"stop_id" TEXT,"stop_name" TEXT,"stop_lat" TEXT,"stop_lon" TEXT,"location_type" TEXT,"parent_station" TEXT,"wheelchair_boarding" TEXT);

CREATE TABLE gtfs_transfers(feed_id TEXT,"from_stop_id" TEXT,"to_stop_id" TEXT,"transfer_type" TEXT,"min_transfer_time" TEXT,"from_route_id" TEXT,"to_route_id" TEXT,"from_trip_id" TEXT,"to_trip_id" TEXT);

CREATE TABLE gtfs_trips(feed_id TEXT,"route_id" TEXT,"service_id" TEXT,"trip_id" TEXT,"trip_headsign" TEXT,"direction_id" TEXT);

CREATE TABLE historical_listings(source_id TEXT,record_id TEXT,city TEXT,bedrooms REAL,rent REAL,
      observed_at TEXT,candidate INTEGER,quality_flags TEXT,source_path TEXT,
      PRIMARY KEY(source_id,record_id));

CREATE TABLE listings ("listing_id" TEXT,"city" TEXT,"bedrooms" REAL,"rent" REAL,"rent_min" REAL,"rent_max" REAL,"rent_basis" TEXT,"property_id" TEXT,"granularity" TEXT,"currency" TEXT,"scraped_at" TEXT,"source_url" TEXT,"historical" INTEGER,"created" TEXT,"source_label" TEXT,"rental_scope" TEXT);

CREATE TABLE market_statistics(source_id TEXT, city TEXT, geography_id TEXT, geography_name TEXT,
      geography_level TEXT, borough TEXT, layout TEXT, metric TEXT, period_start TEXT, period_end TEXT,
      value REAL, moe REAL, unit TEXT, value_status TEXT,
      PRIMARY KEY(source_id,geography_id,layout,metric,period_start));

CREATE TABLE source_revisions(
        lock_sha256 TEXT NOT NULL,source_id TEXT NOT NULL,source_revision TEXT NOT NULL,
        metadata TEXT NOT NULL,PRIMARY KEY(lock_sha256,source_id));

CREATE TABLE sources(source_id TEXT PRIMARY KEY, metadata TEXT NOT NULL);

CREATE TABLE violations(source_id TEXT, record_id TEXT, city TEXT, building_id TEXT, address TEXT,
      unit TEXT, postal_code TEXT, issued_at TEXT, status TEXT, status_at TEXT, severity TEXT,
      description TEXT, quality_flags TEXT, PRIMARY KEY(source_id,record_id));

CREATE UNIQUE INDEX gtfs_route_id ON gtfs_routes(feed_id,route_id);

CREATE UNIQUE INDEX gtfs_stop_id ON gtfs_stops(feed_id,stop_id);

CREATE INDEX gtfs_stop_times_stop ON gtfs_stop_times(feed_id,stop_id);

CREATE INDEX gtfs_stop_times_trip ON gtfs_stop_times(feed_id,trip_id);

CREATE UNIQUE INDEX gtfs_trip_id ON gtfs_trips(feed_id,trip_id);

CREATE INDEX historical_city ON historical_listings(city,source_id);

CREATE INDEX statistics_query ON market_statistics(city,metric,layout,geography_name,period_start);

CREATE INDEX violations_address ON violations(city,address);
