# Free parcel data by state

Which states publish free parcel data covering most or all of the state, and what is
missing. **Only Texas downloads automatically today.** Everything else here is
research for adding more states, not a list of supported states.

Checked on December 31, 2026, from published pages, field lists and metadata. **No
parcel data was downloaded for this table**, so a listed field may still be empty in
some counties. "No usable public source found" means this search found none, not that
none exists. Corrections are welcome: see [CONTRIBUTING.md](../CONTRIBUTING.md).

The screener needs five fields: parcel ID, owner name, market value, improvement
value and tax year.

## Before using a source

- **Check the terms.** Many states publish data without a named license. The table
  says so instead of assuming that reuse is allowed.
- **Check mailing-list rules.** Montana's metadata says state law restricts using
  agency lists of people as mailing lists without their permission. We haven't read the
  law itself. Don't use `parcels outreach` where a rule like this applies.
- **Check what the value means.** Assessed value is not always market value, and
  farmland may be valued by its use.
- **Expect town-based data** in Connecticut, Massachusetts and Vermont, which needs a
  town-to-county lookup.

## Most promising (7)

Texas already downloads automatically. The other six publish most or all of the five
required fields, but the tool can't download them yet.

| State | Access | Terms | Fields present | Missing | Gaps | How checked |
|---|---|---|---|---|---|---|
| [Texas](https://www.geographic.texas.gov/stratmap/land-parcels.html) | Per-county zip, downloaded automatically by the tool | Terms not re-checked | All five | None | Land use blank in some counties | Already built |
| [Montana](https://gisservice.mt.gov/ArcGIS/rest/services/msdi_cadastral_map_v1/MapServer/1) | ArcGIS query, 2,000 a page; statewide and county files at ftp.geoinfo.msl.mt.gov (link from metadata, not tested) | No named license; informational use. Metadata says Montana law restricts using agency lists of people as mailing lists without permission | PARCELID, OwnerName, TotalValue, TotalBuildingValue, TaxYear; also OwnerState, PropType, TotalAcres | None | Described as covering most of Montana; metadata warns of known errors | Field list read; metadata read |
| [Florida](https://services9.arcgis.com/Gh9awoU677aKree0/arcgis/rest/services/Florida_Statewide_Cadastral/FeatureServer/0) | ArcGIS query, 2,000 a page; or per-county files from https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx | Dept. of Revenue: no restrictions unless specified in Chapter 119, F.S. | PARCEL_ID, OWN_NAME, JV, ASMNT_YR, LND_VAL; also OWN_STATE, DOR_UC | Improvement value: no direct column seen; deriving it from JV and LND_VAL needs a decision | Confidential records are redacted. Service copyright text names only Alachua County | Field list read |
| [Connecticut](https://geodata.ct.gov/datasets/45cc26320c634f64a67f1b6c6afbd9d1_0) | Shapefile, GeoJSON or CSV download; ArcGIS service Connecticut_CAMA_and_Parcel_Layer_2025 | CC0 1.0 public domain | Parcel_ID, Owner, Appraised_Land, Appraised_Building, Appraised_Outbuilding, Assessed_Total, Valuation_Year; also Mailing_State, Land_Acres, State_Use | Appraised total: must be summed from its parts | 169 towns have shapes, one unnamed town lacks assessor data; some towns hide all owners. Organized by town, so counties need a lookup | Field list read (service without a year in its name; the 2025 service's fields were not read separately) |
| [Vermont](https://services1.arcgis.com/BkFxaEFNwHqX3tAw/ArcGIS/rest/services/FS_VCGI_OPENDATA_Cadastral_VTPARCELS_poly_standardized_parcels_SP_v1/FeatureServer/0) | ArcGIS query, 2,000 a page; portal at https://geodata.vermont.gov | No named license; planning use only, no warranty | SPAN, OWNER1, REAL_FLV, IMPRV_LV, GLYEAR; also STGL, ACRESGL, CAT | None | Vintage varies by town. Organized by town | Field list read; metadata read |
| [Massachusetts](https://www.mass.gov/info-details/massgis-data-property-tax-parcels) | Statewide zips (7 to 8 GB), per-town files, ArcGIS service | No license stated; not a legal boundary record | LOC_ID, OWNER1, TOTAL_VAL, BLDG_VAL, FY; also OWN_STATE, USE_CODE, LOT_SIZE | None | Assessor table joins to shapes by LOC_ID. LOT_SIZE is in square feet or acres. Fiscal year varies by town | Documentation read |
| [North Carolina](https://services.nconemap.gov/secure/rest/services/NC1Map_Parcels/FeatureServer/1) | ArcGIS query, 5,000 a page; county downloads | No license text seen | parno, ownname, parval, improvval; also mstate, parusecode, gisacres | Tax year: no such column seen | All 100 counties. How well counties fill each field is not confirmed; parvaltype says what the value means | Field list read |

## Needs a value decision (1)

| State | Access | Terms | Fields present | Missing | Gaps | How checked |
|---|---|---|---|---|---|---|
| [Wisconsin](https://www.sco.wisc.edu/parcels/data) | Statewide and per-county files; ArcGIS query, 2,000 a page | Free of charge, no formal license, no warranty | PARCELID, OWNERNME1, IMPVALUE, TAXROLLYEAR; also CNTASSDVALUE, PROPCLASS | Market value for farmland: the schema says ESTFMKVALUE is blank for classes 4, 5 and 5M | The V12 final report suggests some counties do report a value for 5 and 5M, so check the data. Kenosha hides all owners and some counties hide a few. Buffalo and Burnett have unmapped areas | Field list read; schema and final report read |

## Close: one issue to solve (2)

| State | Access | Terms | Fields present | Missing | Gaps | How checked |
|---|---|---|---|---|---|---|
| [Maryland](https://geodata.md.gov/imap/rest/services/PlanningCadastre/MD_ParcelBoundaries/MapServer/0) | ArcGIS query, 1,000 a page | May be freely distributed with metadata intact; derived data must credit the State of Maryland | ACCTID, OWNNAME1, NFMTTLVL, NFMIMPVL; also OWNSTATE, LU, ACRES | Tax year: no column clearly named; LASTASSD needs checking | Owner columns exist, but whether they are filled is not confirmed | Field list read; terms read |
| [West Virginia](https://services.wvgis.wvu.edu/arcgis/rest/services/Planning_Cadastre/WV_Parcels/MapServer) | ArcGIS query, 2,000 a page; join ParcelSummary table to parcels | Public service, as-is; no license stated | CleanParcelID, FullOwnerName, TotalAppraisal, BuildingAppraisal, TaxYear; also OwnerStateCode, LandUseCode, DeededAcres | None | Service says it was updated for tax year 2023, so values may be old | Field list read |

## Partial: some counties (5)

| State | Access | Terms | Fields present | Missing | Gaps | How checked |
|---|---|---|---|---|---|---|
| [Arkansas](https://gis.arkansas.gov/arcgis/rest/services/FEATURESERVICES/Planning_Cadastre/FeatureServer/6) | ArcGIS query, only 200 a page | May be downloaded and used in any manner; as-is | parcelid, ownername, totalvalue, impvalue; also parceltype | Tax year: only camadate and pubdate. Owner state: not seen | Some counties are only partly published | Field list read; metadata read |
| [Minnesota](https://enterprise.gisdata.mn.gov/aghost/rest/services/us_mn_state_mngeo/plan_parcels_open/MapServer/0) | ArcGIS query, 2,000 a page; metadata at https://mnatlas.org/metadata/plan_parcels_open.html | Access and use constraints: none; as-is | county_pin, owner_name, emv_total, emv_bldg, tax_year; also useclass1, acres_deed | Owner state: only inside address lines | 59 of 87 counties (April 2026). Fill rate and use codes vary by county | Field list read; metadata read |
| [Idaho](https://services1.arcgis.com/CNPdEkvnGl65jCX8/arcgis/rest/services/Public_Idaho_Parcels_/FeatureServer/7) | ArcGIS query, 2,000 a page | State points to its Parcel Data Exchange Standard; terms not read | PARCEL_ID, OWNER1, VAL_TOTAL, VAL_IMPVTS; also MAIL_STATE, ASR_CATS, ASR_ACRES | Tax year | Not all 44 counties take part; the list was not found. Whether owner is filled is not confirmed | Field list read; service link found through a third-party page |
| [New York](https://gis.ny.gov/parcels) | Statewide zip; ArcGIS query, 2,000 a page | Planning and general use only; as-is | SWIS_SBL_ID, PRIMARY_OWNER, FULL_MARKET_VAL, ROLL_YR; also MAIL_STATE, PROP_CLASS, ACRES | Improvement value: only TOTAL_AV and LAND_AV, on the assessed basis | The download page names 38 counties of 62; the service says 36. Data is from the 2024 roll | Field list read; page read |
| [Tennessee](https://comptroller.tn.gov/office-functions/pa/gisredistricting/redistricting-and-land-use-maps/parcel-data.html) | Manual form per county. Automated and bulk downloads are not offered | Any use, including commercial | Parcel ID; owner, land use and assessment information described | Exact column names not confirmed | 86 of 95 counties. Missing: Chester, Davidson, Hamilton, Hickman, Knox, Montgomery, Rutherford, Shelby, Williamson. Fits bring-your-own-file | Documentation read |

## Limited: required fields missing (20)

| State | Access | Terms | Fields present | Missing | Gaps | How checked |
|---|---|---|---|---|---|---|
| [Colorado](https://gis.colorado.gov/Public/rest/services/Address_and_Parcel/Colorado_Public_Parcels/MapServer/0) | ArcGIS query, 1,000 a page | None seen | parcel_id, owner, apprValTot, asedValTot; also ownAddStt, landUseCde, landAcres | Improvement value, tax year | Which counties are included is not confirmed | Field list read |
| [New Jersey](https://nj.gov/njgin/edata/parcels/) | Per-county and statewide files; ArcGIS query, 2,000 a page | Free for any use, including commercial; credit requested | PAMS_PIN, NET_VALUE, LAND_VAL, IMPRVT_VAL; also PROP_CLASS, CALC_ACRE | Owner names removed under Daniel's Law; tax year not seen | Government-owner exclusion and owner score cannot work | Field list read; page read |
| [Utah](https://gis.utah.gov/data/cadastre/parcels) | ArcGIS query, 2,000 a page; per-county layers | No constraints; credit State of Utah, SGID | PARCEL_ID, TOTAL_MKT_VALUE, LAND_MKT_VALUE; also PROP_CLASS, PARCEL_ACRES | Owner name; improvement value; tax year (CURRENT_ASOF only) | All 29 counties, but completeness varies | Field list read; page read |
| [Washington](https://services.arcgis.com/jsIt88o09Q0r1j8h/ArcGIS/rest/services/Current_Parcels/FeatureServer/0) | ArcGIS query, 2,000 a page | Not found on the service page | PARCEL_ID_NR, VALUE_LAND, VALUE_BLDG; also LANDUSE_CD | Owner name; tax year; total value must be summed | Only counties with digital parcels; list not found | Field list read |
| [Nebraska](https://giscat.ne.gov/enterprise/rest/services/StatewideParcelsExternal/MapServer/0) | ArcGIS query, 2,000 a page | Page describes official, internal State use, so ask before using | Parcel_ID, Total_Assessed_Value, Improvements_Value; also GIS_Acres | Owner name; tax year | Missing counties not listed | Field list read |
| [Mississippi](https://maris.mississippi.edu/HTML/DATA/data_Cadastral/CadastralFramework.html) | East and west zips, county files (2024) | 2024 metadata: no access or use limits; a 2026 disclaimer was not read | PARNO, OWNNAME; also MSTATE1, TAXACRES | Value and tax year fields not confirmed | Page says all 82 counties | Metadata read, but its field list was cut off |
| [Iowa](https://services3.arcgis.com/kd9gaiUExYqUbnoq/arcgis/rest/services/Iowa_Parcels_2017/FeatureServer/0) | ArcGIS query, 2,000 a page | None stated | PARCELNUMB, DEEDHOLDER; also PARCELCLAS | All values; tax year | 2017 data. Official ownership of this copy not confirmed | Field list read |
| [Arizona](https://azwatermaps.azwater.gov/arcgis/rest/services/General/Parcels/MapServer) | ArcGIS service, one layer per county | None seen | APN, OWNER_NAME; also ACRES_US | All values; land use; tax year | All 15 counties, but mostly 2023 data; Greenlee is 2021 | Field list read |
| [Pennsylvania](https://gis.dep.pa.gov/depgisprd/rest/services/Parcels/PA_Parcels/MapServer/0) | ArcGIS service, 1,000 a page | None stated | PARCEL_ID, OWNER_NAME; also ACREAGE | All values; land use; tax year | Service calls itself a partial dataset | Field list read |
| [Indiana](https://gisdata.in.gov/server/rest/services/Hosted/Parcel_Boundaries_of_Indiana_Current/FeatureServer/0) | ArcGIS query, 2,000 a page | None stated | STATE_PARCEL_ID; also DLGF_PROP_CLASS_CODE | Owner, all values, tax year | A separate state assessment file might fill this gap; not checked | Field list read |
| [Ohio](https://ohioparcels-geohio.hub.arcgis.com/) | ArcGIS query, 2,000 a page | Not read on an official page | StateParcelID; also StateLUC, MailState | Owner, all values, tax year | Third-party page says all 88 counties | Field list read |
| [Virginia](https://gismaps.vdem.virginia.gov/arcgis/rest/services/VA_Base_Layers/VA_Parcels/MapServer/0) | ArcGIS query, 1,000 a page | No license seen | PARCELID | Owner, values, land use, tax year | Shapes and IDs only | Field list read |
| [Maine](https://services1.arcgis.com/RbMX0mRVOFNTdLzd/ArcGIS/rest/services/Parcels/FeatureServer) | ArcGIS query, 2,000 a page | None stated | Parcel_ID | Owner, values, land use, tax year | Towns submit voluntarily. Unorganized areas are a separate service | Field list read |
| [Delaware](https://enterprise.firstmap.delaware.gov/arcgis/rest/services/PlanningCadastre/DE_StateParcels/FeatureServer/0) | ArcGIS query, 2,000 a page | None stated | PIN; also ACRES | Owner, values, land use, tax year | Shapes and IDs only | Field list read |
| [Hawaii](https://geodata.hawaii.gov/arcgis/rest/services/ParcelsZoning/MapServer/25) | ArcGIS query, 1,000 a page | Visual reference only | tmk; also gisacres | Owner, values, land use, tax year | May 2026, all four counties. NLCD canopy data also excludes Hawaii | Field list read |
| [New Hampshire](https://nhgeodata.unh.edu/nhgeodata/rest/services/CAD/ParcelMosaic/MapServer) | ArcGIS query, 2,000 a page | None stated | PID; also SLU use code, CamaYear | Owner and values: none seen | Some areas have lines instead of parcel shapes | Field list read |
| [Rhode Island](https://risegis.ri.gov/hosting/rest/services/RIDEM/Tax_Parcels/MapServer) | ArcGIS service | Viewers must show the State's disclaimer | not confirmed | Owner and value fields not confirmed | Credits 37 towns | Service page read; fields could not be opened |
| [Wyoming](https://wyo-prop-div.wyo.gov/assessment-data-download) | Assessment data page (current to January 1, 2026); a separate parcel service exists | None stated | not confirmed | All fields unconfirmed | Files on the page could not be seen. Worth a manual look | Page exists; contents not readable |
| [North Dakota](https://gishubdata-ndgov.hub.arcgis.com/datasets/NDGOV::ndgishub-parcels?layer=1) | State GIS Hub; parcel layer plus a tax roll table | not confirmed | not confirmed | All fields unconfirmed | Worth a manual look, because a tax roll table is published | Page exists; contents not readable |
| [Alaska](https://arcgis.dnr.alaska.gov/arcgis/rest/services/OpenData/Administrative_BoroughParcels/FeatureServer) | ArcGIS service, one layer per borough | Archive; State says seek current sources | not confirmed | Fields not checked | Six boroughs only. NLCD canopy data also excludes Alaska | Service page read |

## No usable public source found (15)

| State | Access | Terms | Fields present | Missing | Gaps | How checked |
|---|---|---|---|---|---|---|
| [Alabama](https://www.revenue.alabama.gov/property-tax/property-appraisal-and-assessment/) | None found; use bring-your-own-file | n/a | n/a | n/a | No statewide download turned up; page not opened | Weak: search results or secondary source |
| [California](https://gis.water.ca.gov/arcgis/rest/services/planning/i15_Parcels_Assessor_Lightbox/MapServer/0) | None found; use bring-your-own-file | n/a | n/a | n/a | Statewide layer is supplied by LightBox, a commercial vendor, and has no owner or tax data. Reuse rights not stated | Field list read |
| [Georgia](https://gio.ga.gov/?p=9) | None found; use bring-your-own-file | n/a | n/a | n/a | State page does not mention parcels. A secondary survey reports 0% public access | Weak: search results or secondary source |
| [Illinois](https://maps.isgs.illinois.edu/arcgis/rest/services/IL_Parcels/Illinois_Parcels_Database/MapServer) | None found; use bring-your-own-file | n/a | n/a | n/a | A statewide parcel service exists but asks for a login | Login page seen |
| [Kansas](https://orkahub.kansasgis.org/pages/request) | None found; use bring-your-own-file | n/a | n/a | n/a | State report card says public release of parcel boundaries still needs work | Documentation read |
| [Kentucky](https://technology.ky.gov/GIS/GIAC%20Meeting%20Minutes/April%2015,%202026.pdf) | None found; use bring-your-own-file | n/a | n/a | n/a | 108 counties have submitted data to the state, but only a few offer open data | Documentation read |
| [Louisiana](https://nsgic.org/wp-content/uploads/2023/04/2025GMAAllReportCardsForPublish.pdf) | None found; use bring-your-own-file | n/a | n/a | n/a | No statewide download turned up | Weak: search results or secondary source |
| [Michigan](https://www.michigan.gov/dtmb/services/maps/mgf-data-hub/boundaries-and-mgf/boundary-faqs) | None found; use bring-your-own-file | n/a | n/a | n/a | State says its statewide layer is for internal use only | Documentation read |
| [Missouri](https://nsgic.org/wp-content/uploads/2023/04/2025GMAAllReportCardsForPublish.pdf) | None found; use bring-your-own-file | n/a | n/a | n/a | State report card says parcel data stays at the local level | Documentation read |
| [Nevada](https://arcgis.water.nv.gov/arcgis/rest/services/BaseLayers/County_Parcels_in_Nevada/MapServer/0) | None found; use bring-your-own-file | n/a | n/a | n/a | Service is visible, but its page says the data cannot be shared outside the department under NRS 250. Do not use | Field list read |
| [New Mexico](https://www.tax.newmexico.gov/businesses/data-download/) | None found; use bring-your-own-file | n/a | n/a | n/a | State tax department says it does not publish county parcel data | Documentation read |
| [Oklahoma](https://nsgic.org/wp-content/uploads/2023/04/2025GMAAllReportCardsForPublish.pdf) | None found; use bring-your-own-file | n/a | n/a | n/a | No statewide download turned up | Weak: search results or secondary source |
| [Oregon](https://catalog.data.gov/dataset/ormap-the-oregon-property-tax-map) | None found; use bring-your-own-file | n/a | n/a | n/a | A public map exists, but the page sends users to county assessors for tax lots | Documentation read |
| [South Carolina](https://rfa.sc.gov/mapping) | None found; use bring-your-own-file | n/a | n/a | n/a | State page does not say. A secondary survey reports 6 of 46 counties public | Weak: search results or secondary source |
| [South Dakota](https://nsgic.org/wp-content/uploads/2023/04/2025GMAAllReportCardsForPublish.pdf) | None found; use bring-your-own-file | n/a | n/a | n/a | A secondary survey reports full digital coverage but 0% public access | Weak: search results or secondary source |

## Other sources used

- [NSGIC 2025 state report cards](https://nsgic.org/wp-content/uploads/2023/04/2025GMAAllReportCardsForPublish.pdf)
- [Secondary survey of parcel access by state](https://mmcganalytics.com/articles/state-of-us-parcel-records/)
