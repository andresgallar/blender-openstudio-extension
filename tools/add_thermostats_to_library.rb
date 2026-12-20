# Add standard thermostats (heating and cooling setpoint schedules) to a standards library.
#
# Run with the OpenStudio CLI, which ships the openstudio-standards gem, after
# build_standards_library.rb:
#
#   openstudio execute_ruby_script tools/add_thermostats_to_library.rb src/libraries/necb2020
#   openstudio execute_ruby_script tools/add_thermostats_to_library.rb src/libraries/ashrae_90_1_2019
#
# For every space type in <lib>.osm, openstudio-standards makes the thermostat its
# template prescribes. Space types with the same heating and cooling schedules share one
# thermostat. <lib>.json gets a "thermostats" list and a "thermostat" per space type.

require 'json'
require 'openstudio'
require 'openstudio-standards'

base = ARGV[0] or abort('usage: add_thermostats_to_library.rb <library path without extension>')
OpenStudio::Logger.instance.standardOutLogger.setLogLevel(OpenStudio::Error)
index = JSON.parse(File.read("#{base}.json"))
model = OpenStudio::Model::Model.load(OpenStudio::Path.new("#{base}.osm")).get
std = Standard.build(index['template'])

# Remove thermostats of an earlier run, so the script can be re-run.
model.getThermostatSetpointDualSetpoints.each(&:remove)

def setpoint(schedule, pick)
  return nil if schedule.empty?
  sch = schedule.get.to_ScheduleRuleset
  return nil if sch.empty?
  sch = sch.get
  days = [sch.defaultDaySchedule] + sch.scheduleRules.map(&:daySchedule)
  values = days.flat_map { |d| d.values.to_a }
  values.empty? ? nil : values.send(pick).round(1)
end

def short(name)
  # "NECB-A-Thermostat Setpoint-Heating" -> "NECB-A"; "College HTGSETP_SCH" -> "College";
  # "ApartmentMidRise HTGSETP_OFF_SCH_NO_OPTIMUM" -> "ApartmentMidRise OFF NO OPTIMUM"
  name.sub(/-?Thermostat Setpoint-Heating/i, '').sub(/HTGSETP_?/i, '').gsub(/(^|[_ ])SCH(?=_|$)/i, ' ')
      .tr('_', ' ').squeeze(' ').strip
end

by_pair = {}
thermostat_of = {}
model.getSpaceTypes.sort_by(&:nameString).each do |st|
  next unless std.space_type_apply_thermostat_schedules(st)

  made = model.getThermostatSetpointDualSetpoints.find { |t| t.nameString == "#{st.nameString} Thermostat" }
  next if made.nil?

  heat = made.heatingSetpointTemperatureSchedule
  cool = made.coolingSetpointTemperatureSchedule
  if heat.empty? || cool.empty?
    made.remove
    next
  end
  key = [heat.get.nameString, cool.get.nameString]
  if by_pair.key?(key)
    made.remove
  else
    label = short(key[0])
    label = key[0] if label.empty?
    made.setName("#{index['title']} - Thermostat #{label}")
    by_pair[key] = {
      'name' => made.nameString,
      'heating_schedule' => key[0],
      'cooling_schedule' => key[1],
      'heating_c' => setpoint(heat, :max),
      'cooling_c' => setpoint(cool, :min),
      'space_types' => 0
    }
  end
  by_pair[key]['space_types'] += 1
  thermostat_of[st.nameString] = by_pair[key]['name']
end

index['space_types'].each { |item| item['thermostat'] = thermostat_of[item['name']] if thermostat_of[item['name']] }
index['thermostats'] = by_pair.values.sort_by { |t| t['name'] }
model.save(OpenStudio::Path.new("#{base}.osm"), true)
File.write("#{base}.json", JSON.pretty_generate(index) + "\n")
puts "#{index['title']}: #{index['thermostats'].size} thermostats for #{thermostat_of.size} space types"
