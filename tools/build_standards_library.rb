# Build a standards library (.osm + .json index) for OpenStudio for Blender.
#
# Run with the OpenStudio CLI, which ships the openstudio-standards gem:
#
#   NECB_CONSTRUCTIONS_OSM=<checkout>/lib/openstudio-standards/standards/necb/common/construction_defaults.osm \
#   openstudio execute_ruby_script tools/build_standards_library.rb NECB2020 src/libraries
#   openstudio -I <openstudio-standards checkout>/lib execute_ruby_script \
#       tools/build_standards_library.rb 90.1-2019 src/libraries
#
# The .osm holds every space type of the template (loads, schedules, outdoor air, rendering
# colour) and construction sets per climate zone. The .json index lets Blender list them
# without loading the model; only the items a model uses are copied into it on export.

require 'json'
require 'openstudio'
require 'openstudio-standards'

template = ARGV[0] or abort('usage: build_standards_library.rb <90.1-2019|NECB2020> <out dir> [source note]')
out_dir = ARGV[1] or abort('missing output directory')
source_note = ARGV[2] || ''
Dir.mkdir(out_dir) unless Dir.exist?(out_dir)

OpenStudio::Logger.instance.standardOutLogger.setLogLevel(OpenStudio::Error)
std = Standard.build(template)
model = OpenStudio::Model::Model.new
index = {
  'id' => (template.start_with?('NECB') ? template.downcase : "ashrae_#{template}").gsub(/[^a-z0-9]+/i, '_').downcase,
  'template' => template,
  'openstudio_standards' => OpenstudioStandards::VERSION,
  'source' => source_note,
  'space_types' => [],
  'construction_sets' => []
}

def rgb_of(space_type)
  color = space_type.renderingColor
  return nil if color.empty?
  c = color.get
  [c.renderingRedValue, c.renderingGreenValue, c.renderingBlueValue]
end

necb = template.start_with?('NECB')
title = necb ? template.sub('NECB', 'NECB ') : template
index['title'] = necb ? title : "ASHRAE #{template}"

# ---------------------------------------------------------------------------
# Space types
# ---------------------------------------------------------------------------
rows = std.standards_data['space_types']
rows = rows.select { |r| r['template'] == template } unless necb
rows = rows.reject { |r| r['space_type'].to_s.include?('undefined') } # placeholders without loads
rows.each do |row|
  bt = row['building_type']
  st_name = row['space_type']
  st = OpenStudio::Model::SpaceType.new(model)
  st.setStandardsTemplate(template)
  st.setStandardsBuildingType(bt)
  st.setStandardsSpaceType(st_name)
  label = if necb
            bt == 'Space Function' ? st_name : "#{bt} (whole building)"
          else
            "#{bt} - #{st_name}"
          end
  st.setName("#{title} - #{label}")
  std.space_type_apply_rendering_color(st)
  if necb
    std.space_type_apply_internal_loads(space_type: st, lights_type: 'NECB_Default', lights_scale: 1.0)
  else
    std.space_type_apply_internal_loads(st)
  end
  std.space_type_apply_internal_load_schedules(st)
  index['space_types'] << {
    'name' => st.nameString,
    'building_type' => necb && bt == 'Space Function' ? 'Space function' : (necb ? 'Whole building' : bt),
    'space_type' => necb && bt != 'Space Function' ? bt : st_name,
    'rgb' => rgb_of(st)
  }
end

# ---------------------------------------------------------------------------
# Construction sets
# ---------------------------------------------------------------------------
if necb
  # NECB sets U-values by heating degree-days (HDD18). One set per NECB climate zone,
  # evaluated at an HDD inside the zone, starting from the BTAP mass construction set.
  zones = [['4', 'HDD < 3000', 2500], ['5', 'HDD 3000-3999', 3500], ['6', 'HDD 4000-4999', 4500],
           ['7A', 'HDD 5000-5999', 5500], ['7B', 'HDD 6000-6999', 6500], ['8', 'HDD >= 7000', 7500]]
  table = std.standards_data['surface_thermal_transmittance']
  u_value = lambda do |hdd, bc, surface|
    row = table.find { |r| r['boundary_condition'] == bc && r['surface'] == surface }
    eval(row['formula'])
  end
  zones.each do |cz, range, hdd|
    # The gem bundled in the CLI can't open its own construction_defaults.osm from the
    # embedded file system: pass a checkout's copy in NECB_CONSTRUCTIONS_OSM then.
    base = if ENV['NECB_CONSTRUCTIONS_OSM']
             std.model_add_construction_set_from_osm(model: model, osm_path: ENV['NECB_CONSTRUCTIONS_OSM'])
           else
             std.model_add_construction_set_from_osm(model: model)
           end
    BTAP::Resources::Envelope::ConstructionSets.customize_default_surface_construction_set!(
      model: model,
      name: "#{title} - Climate Zone #{cz} (#{range})",
      default_surface_construction_set: base,
      ext_wall_cond: u_value.call(hdd, 'Outdoors', 'Wall'),
      ext_floor_cond: u_value.call(hdd, 'Outdoors', 'Floor'),
      ext_roof_cond: u_value.call(hdd, 'Outdoors', 'RoofCeiling'),
      ground_wall_cond: u_value.call(hdd, 'Ground', 'Wall'),
      ground_floor_cond: u_value.call(hdd, 'Ground', 'Floor'),
      ground_roof_cond: u_value.call(hdd, 'Ground', 'RoofCeiling'),
      fixed_window_cond: u_value.call(hdd, 'Outdoors', 'Window'),
      operable_window_cond: u_value.call(hdd, 'Outdoors', 'Window'),
      glass_door_cond: u_value.call(hdd, 'Outdoors', 'Window'),
      door_construction_cond: u_value.call(hdd, 'Outdoors', 'Door'),
      overhead_door_cond: u_value.call(hdd, 'Outdoors', 'Door'),
      skylight_cond: u_value.call(hdd, 'Outdoors', 'Skylight'),
      tubular_daylight_dome_cond: u_value.call(hdd, 'Outdoors', 'Skylight'),
      tubular_daylight_diffuser_cond: u_value.call(hdd, 'Outdoors', 'Skylight')
    )
    base.remove if base.directUseCount.zero? && model.getDefaultConstructionSets.size > 1 && base.nameString == 'BTAP-Mass'
    cs = model.getDefaultConstructionSets.find { |s| s.nameString.start_with?("#{title} - Climate Zone #{cz} ") }
    index['construction_sets'] << { 'name' => cs.nameString, 'climate_zone' => cz, 'category' => range }
  end
  model.getDefaultConstructionSets.each { |s| s.remove unless s.nameString.start_with?(title) }
else
  # 90.1 construction sets are defined per prototype building, but they reduce to these
  # wall / roof / building-category combinations; one set per combination and climate zone.
  kinds = [
    ['Office', nil, 'No', 'Nonresidential - Mass walls, insulated roof deck'],
    ['MediumOffice', nil, 'No', 'Nonresidential - Steel-framed walls, insulated roof deck'],
    ['SmallOffice', nil, 'No', 'Nonresidential - Wood-framed walls, attic roof'],
    ['Warehouse', 'Fine', 'No', 'Nonresidential - Metal building'],
    ['LargeHotel', 'GuestRoom', 'Yes', 'Residential - Mass walls, insulated roof deck'],
    ['MidriseApartment', nil, 'Yes', 'Residential - Steel-framed walls, insulated roof deck'],
    ['Warehouse', nil, 'No', 'Semiheated - Metal building']
  ]
  # 90.1 does not split zones 7 and 8 into A/B: 7A and 8A stand for them.
  zones = %w[0A 0B 1A 1B 2A 2B 3A 3B 3C 4A 4B 4C 5A 5B 5C 6A 6B 7 8]
  zones.each do |cz|
    kinds.each do |bt, spc, res, label|
      lookup = %w[7 8].include?(cz) ? "#{cz}A" : cz
      cs = std.model_add_construction_set(model, "ASHRAE 169-2013-#{lookup}", bt, spc, res)
      if cs.empty?
        warn "no construction set for #{cz} #{bt} #{spc}"
        next
      end
      cs = cs.get
      cs.setName("#{template} - CZ #{cz} - #{label}")
      index['construction_sets'] << { 'name' => cs.nameString, 'climate_zone' => cz, 'category' => label }
    end
  end
end

model.getThermostatSetpointDualSetpoints.each(&:remove)
id = index['id']
model.save(OpenStudio::Path.new(File.join(out_dir, "#{id}.osm")), true)
File.write(File.join(out_dir, "#{id}.json"), JSON.pretty_generate(index) + "\n")
puts "#{id}: #{index['space_types'].size} space types, #{index['construction_sets'].size} construction sets"
