-- 海枢 S1，SQLite 3.37+，单公司单账户演练。货币为 USD，金额为整数美分。
PRAGMA foreign_keys=ON;
CREATE TABLE batch(id TEXT PRIMARY KEY,source TEXT NOT NULL,digest TEXT NOT NULL,stage TEXT NOT NULL CHECK(stage IN('preview','hold','live')),UNIQUE(source,digest)) STRICT;
CREATE TABLE source_row(batch_id TEXT REFERENCES batch NOT NULL,row_no INTEGER NOT NULL CHECK(row_no>1),raw TEXT NOT NULL,PRIMARY KEY(batch_id,row_no)) STRICT;
CREATE TABLE sale(shop TEXT,order_id TEXT,item TEXT,sku TEXT NOT NULL,qty INTEGER NOT NULL CHECK(qty>0),cancelled INTEGER NOT NULL CHECK(cancelled BETWEEN 0 AND qty),due_at TEXT,PRIMARY KEY(shop,order_id,item)) STRICT;
CREATE TABLE parcel(id TEXT PRIMARY KEY,warehouse TEXT NOT NULL,carrier TEXT NOT NULL,service TEXT NOT NULL,shipped TEXT NOT NULL,remote INTEGER CHECK(remote IN(0,1)),proof TEXT,resend_of TEXT REFERENCES parcel,CHECK(id<>resend_of)) STRICT;
CREATE TABLE tracking(parcel TEXT REFERENCES parcel,number TEXT,valid_from TEXT,valid_to TEXT,PRIMARY KEY(parcel,number,valid_from),CHECK(valid_to IS NULL OR valid_from<valid_to)) STRICT;
CREATE TABLE contents(shop TEXT,order_id TEXT,item TEXT,parcel TEXT REFERENCES parcel,units INTEGER NOT NULL CHECK(units>0),kind TEXT CHECK(kind IN ('SALE','RESEND')),PRIMARY KEY(shop,order_id,item,parcel),FOREIGN KEY(shop,order_id,item) REFERENCES sale) STRICT;
CREATE TABLE rate(version TEXT PRIMARY KEY,carrier TEXT NOT NULL,service TEXT NOT NULL,start TEXT NOT NULL,stop TEXT NOT NULL,base INTEGER NOT NULL CHECK(base>=0),remote INTEGER NOT NULL CHECK(remote>=0),clause TEXT NOT NULL,CHECK(start<stop)) STRICT;
CREATE TABLE charge(id TEXT PRIMARY KEY,account TEXT NOT NULL,invoice TEXT NOT NULL,line TEXT NOT NULL,rev INTEGER NOT NULL CHECK(rev>0),parcel TEXT REFERENCES parcel,fee TEXT NOT NULL CHECK(fee IN ('BASE','REMOTE')),cents INTEGER NOT NULL CHECK(cents>=0),currency TEXT NOT NULL CHECK(currency='USD'),batch_id TEXT NOT NULL,row_no INTEGER NOT NULL,FOREIGN KEY(batch_id,row_no) REFERENCES source_row,UNIQUE(account,invoice,line,rev),UNIQUE(batch_id,row_no)) STRICT;
CREATE TABLE finding(id TEXT PRIMARY KEY,run TEXT NOT NULL,parcel TEXT REFERENCES parcel,fee TEXT NOT NULL,version TEXT REFERENCES rate,rule TEXT NOT NULL,due INTEGER,actual INTEGER NOT NULL,reason TEXT NOT NULL,UNIQUE(run,parcel,fee)) STRICT;
CREATE TABLE basis(finding TEXT REFERENCES finding,charge TEXT REFERENCES charge,proof TEXT,PRIMARY KEY(finding,charge)) STRICT;
CREATE TABLE ticket(id TEXT PRIMARY KEY,finding TEXT NOT NULL REFERENCES finding,owner TEXT,ver INTEGER NOT NULL CHECK(ver>0),status TEXT NOT NULL CHECK(status IN('review','missing','approval','waiting','open','partial','closed','reopened','excluded','hold'))) STRICT;
CREATE TABLE acceptance(ticket TEXT PRIMARY KEY REFERENCES ticket,receipt TEXT NOT NULL UNIQUE,agreed INTEGER NOT NULL CHECK(agreed>0),on_day TEXT NOT NULL,actor TEXT NOT NULL) STRICT;
CREATE TABLE credit(id TEXT PRIMARY KEY,cents INTEGER NOT NULL CHECK(cents<0),currency TEXT NOT NULL CHECK(currency='USD'),effective TEXT NOT NULL,known TEXT NOT NULL,proof TEXT,CHECK(known>=effective)) STRICT;
CREATE TABLE allocation(id TEXT PRIMARY KEY,credit TEXT NOT NULL REFERENCES credit,ticket TEXT NOT NULL REFERENCES acceptance,amount INTEGER NOT NULL,day TEXT NOT NULL,actor TEXT NOT NULL,undo TEXT UNIQUE REFERENCES allocation,CHECK((amount>0 AND undo IS NULL) OR (amount<0 AND undo IS NOT NULL))) STRICT;
CREATE TRIGGER guard BEFORE INSERT ON allocation BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM allocation WHERE (ticket=NEW.ticket OR credit=NEW.credit) AND day>NEW.day) THEN RAISE(ABORT,'backdated allocation') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM credit WHERE id=NEW.credit AND known<=NEW.day AND length(trim(proof))>0) OR NOT EXISTS(SELECT 1 FROM acceptance WHERE ticket=NEW.ticket AND on_day<=NEW.day) THEN RAISE(ABORT,'missing proof or date') END;
 SELECT CASE WHEN NEW.undo IS NOT NULL AND NOT EXISTS(SELECT 1 FROM allocation WHERE id=NEW.undo AND ticket=NEW.ticket AND credit=NEW.credit AND amount=-NEW.amount AND day<=NEW.day AND undo IS NULL) THEN RAISE(ABORT,'invalid reversal') END;
 SELECT CASE WHEN NEW.amount+(SELECT coalesce(sum(amount),0) FROM allocation WHERE credit=NEW.credit)>(SELECT -cents FROM credit WHERE id=NEW.credit) THEN RAISE(ABORT,'credit limit') END;
 SELECT CASE WHEN NEW.amount+(SELECT coalesce(sum(amount),0) FROM allocation WHERE ticket=NEW.ticket)>(SELECT agreed FROM acceptance WHERE ticket=NEW.ticket) THEN RAISE(ABORT,'ticket limit') END;
END;
CREATE TRIGGER no_edit BEFORE UPDATE ON allocation BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER no_remove BEFORE DELETE ON allocation BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TABLE event(id INTEGER PRIMARY KEY,ticket TEXT REFERENCES ticket,action TEXT NOT NULL,actor TEXT NOT NULL,business_day TEXT NOT NULL,known TEXT NOT NULL,proof TEXT,operation TEXT NOT NULL UNIQUE) STRICT;
CREATE VIEW balance AS SELECT a.ticket,a.agreed,coalesce(sum(b.amount),0) AS applied,a.agreed-coalesce(sum(b.amount),0) AS remaining FROM acceptance a LEFT JOIN allocation b ON a.ticket=b.ticket GROUP BY a.ticket,a.agreed;