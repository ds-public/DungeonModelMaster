using System ;
using System.Collections.Generic ;
using System.IO ;

using UnityEditor ;

using UnityEngine ;


namespace DungeonModelMaster
{
	/// <summary>アニメーション JSON を AnimationClip に変換する。</summary>
	public static class ClipBuilder
	{
		private const float FrameRate = 60 ;

		// 点と点の最短の間隔（秒）
		private const float MinimumInterval = 0.0005f ;

		// OutBounce で着地する時刻の割合
		private static readonly float[] s_landings = { 1 / 2.75f, 2 / 2.75f, 2.5f / 2.75f } ;

		// 値は JsonUtility が入れるため、代入がないという警告は当てはまらない
		#pragma warning disable 0649

		[Serializable]
		private sealed class Source
		{
			public string	type ;
			public int		formatVersion ;
			public string	name ;
			public string	target ;
			public float	duration ;
			public bool		loop ;
			public Track[]	tracks ;
			public Signal[]	events ;
		}

		[Serializable]
		private sealed class Track
		{
			public string	node ;
			public string	property ;
			public Key[]	keys ;
		}

		[Serializable]
		private sealed class Key
		{
			public float	time ;
			public float[]	value ;
			public string	ease ;
		}

		[Serializable]
		private sealed class Signal
		{
			public float	time ;
			public string	name ;
		}

		#pragma warning restore 0649

		/// <summary>曲線の 1 点。IsHeld なら、次の点まで値を保つ。</summary>
		private struct Sample
		{
			public float	Time ;
			public Vector3	Value ;
			public bool		IsHeld ;
		}

		//-----------------------------------------------------------
		// 右手系（Y が上）から Unity の左手系への変換

		public static Vector3 ToPosition( float[] value )
		{
			return new Vector3( - value[ 0 ], value[ 1 ], value[ 2 ] ) ;
		}

		public static Quaternion ToRotation( float[] angles )
		{
			return Quaternion.Euler( angles[ 0 ], - angles[ 1 ], - angles[ 2 ] ) ;
		}

		//-----------------------------------------------------------

		public static AnimationClip Build( string jsonPath, PartList.Part part )
		{
			var source = JsonUtility.FromJson<Source>( File.ReadAllText( jsonPath ) ) ;

			if( source.type != "dungeonAnimation" || source.formatVersion != 1 || source.target != part.id )
			{
				throw new NotSupportedException( $"対応していないアニメーションです: {jsonPath}" ) ;
			}

			var bindings	= new List<EditorCurveBinding>() ;
			var curves		= new List<AnimationCurve>() ;

			foreach( Track track in source.tracks )
			{
				PartList.Node node		= Array.Find( part.assembly, _ => _.node == track.node ) ?? throw new InvalidDataException( $"{part.id} に部品 {track.node} がありません" ) ;
				List<Sample> samples	= GetSamples( track, source.duration ) ;

				if( track.property == "position" )
				{
					AddCurves( bindings, curves, node.node, "m_LocalPosition", samples, GetPositions( samples, ToPosition( node.position ) ) ) ;
				}
				else
				if( track.property == "rotation" )
				{
					AddCurves( bindings, curves, node.node, "m_LocalRotation", samples, GetRotations( samples, ToRotation( node.rotation ) ) ) ;
				}
				else
				{
					throw new NotSupportedException( $"対応していない動きです: {track.property}" ) ;
				}
			}

			var clip = new AnimationClip()
			{
				name		= source.name,
				frameRate	= FrameRate
			} ;

			AnimationUtility.SetEditorCurves( clip, bindings.ToArray(), curves.ToArray() ) ;

			AnimationClipSettings settings = AnimationUtility.GetAnimationClipSettings( clip ) ;
			settings.loopTime = source.loop ;
			AnimationUtility.SetAnimationClipSettings( clip, settings ) ;

			// 受け取る処理がない場合に、エラーを出さない
			AnimationUtility.SetAnimationEvents( clip, Array.ConvertAll( source.events ?? Array.Empty<Signal>(), _ => new AnimationEvent()
			{
				time			= _.time,
				functionName	= _.name,
				messageOptions	= SendMessageOptions.DontRequireReceiver
			} ) ) ;

			return clip ;
		}

		private static List<float[]> GetPositions( List<Sample> samples, Vector3 origin )
		{
			return samples.ConvertAll( _ => new[]{ origin.x - _.Value.x, origin.y + _.Value.y, origin.z + _.Value.z } ) ;
		}

		/// <summary>差の回転は親の軸で掛ける。裏返して置いた扉も、指定した向きに回る。</summary>
		private static List<float[]> GetRotations( List<Sample> samples, Quaternion origin )
		{
			var values		= new List<float[]>() ;
			Quaternion last	= origin ;

			foreach( Sample sample in samples )
			{
				Quaternion value = ToRotation( new[]{ sample.Value.x, sample.Value.y, sample.Value.z } ) * origin ;

				// 同じ向きを表す 2 つの値のうち、直前に近い方を選ぶ
				if( Quaternion.Dot( value, last ) < 0 )
				{
					value = new Quaternion( - value.x, - value.y, - value.z, - value.w ) ;
				}

				last = value ;
				values.Add( new[]{ value.x, value.y, value.z, value.w } ) ;
			}

			return values ;
		}

		/// <summary>Ease の形を保つため、毎秒 60 回の値に直す。Step だけは切り替わりを保つ。</summary>
		private static List<Sample> GetSamples( Track track, float duration )
		{
			Key[] keys	= track.keys ;
			var samples	= new List<Sample>() ;

			if( keys[ 0 ].time > 0 )
			{
				samples.Add( new Sample(){ Time = 0, Value = GetValue( keys[ 0 ] ) } ) ;
			}

			for( int i = 0 ; i < keys.Length ; i ++ )
			{
				Vector3 from	= GetValue( keys[ i ] ) ;
				bool isLast		= i == keys.Length - 1 ;
				bool isStep		= isLast == false && keys[ i + 1 ].ease == "Step" ;

				samples.Add( new Sample(){ Time = keys[ i ].time, Value = from, IsHeld = isStep } ) ;

				if( isLast == true || isStep == true )
				{
					continue ;
				}

				Vector3 change	= GetValue( keys[ i + 1 ] ) - from ;
				float length	= keys[ i + 1 ].time - keys[ i ].time ;

				foreach( float offset in GetOffsets( keys[ i + 1 ].ease, length ) )
				{
					samples.Add( new Sample(){ Time = keys[ i ].time + offset, Value = from + change * Evaluate( keys[ i + 1 ].ease, offset / length ) } ) ;
				}
			}

			Key last = keys[ keys.Length - 1 ] ;

			if( last.time < duration )
			{
				samples.Add( new Sample(){ Time = duration, Value = GetValue( last ) } ) ;
			}

			return samples ;
		}

		/// <summary>2 つのキーの間で点を置く時刻。弾む動きは、着地の瞬間にも点を置き、跳ね返りの角を削らない。</summary>
		private static List<float> GetOffsets( string ease, float length )
		{
			var offsets		= new List<float>() ;
			float[] corners	= ease == "OutBounce" ? Array.ConvertAll( s_landings, _ => _ * length ) : Array.Empty<float>() ;

			// 次のキーのすぐ手前に点を置かないよう、端数を切り捨てる
			int count = Mathf.CeilToInt( length * FrameRate - 0.01f ) ;

			for( int n = 1 ; n < count ; n ++ )
			{
				float offset = n / FrameRate ;

				// 着地の瞬間とほぼ重なる点は省く
				if( Array.Exists( corners, _ => Mathf.Abs( _ - offset ) < MinimumInterval ) == false )
				{
					offsets.Add( offset ) ;
				}
			}

			offsets.AddRange( corners ) ;
			offsets.Sort() ;
			return offsets ;
		}

		private static Vector3 GetValue( Key key )
		{
			return new Vector3( key.value[ 0 ], key.value[ 1 ], key.value[ 2 ] ) ;
		}

		private static void AddCurves( List<EditorCurveBinding> bindings, List<AnimationCurve> curves, string path, string property, List<Sample> samples, List<float[]> values )
		{
			for( int axis = 0 ; axis < values[ 0 ].Length ; axis ++ )
			{
				var keys = new Keyframe[ samples.Count ] ;

				for( int i = 0 ; i < keys.Length ; i ++ )
				{
					float before	= i == 0 ? 0 : GetSlope( samples, values, axis, i - 1 ) ;
					float after		= i == keys.Length - 1 ? 0 : GetSlope( samples, values, axis, i ) ;
					keys[ i ]		= new Keyframe( samples[ i ].Time, values[ i ][ axis ], before, after ) ;
				}

				bindings.Add( EditorCurveBinding.FloatCurve( path, typeof( Transform ), property + "." + "xyzw"[ axis ] ) ) ;
				curves.Add( new AnimationCurve( keys ) ) ;
			}
		}

		/// <summary>点の間を直線で結ぶ傾き。無限大は、次の点まで値を保つことを表す。</summary>
		private static float GetSlope( List<Sample> samples, List<float[]> values, int axis, int i )
		{
			return samples[ i ].IsHeld ? float.PositiveInfinity : ( values[ i + 1 ][ axis ] - values[ i ][ axis ] ) / ( samples[ i + 1 ].Time - samples[ i ].Time ) ;
		}

		private static float Evaluate( string ease, float t )
		{
			float rest = 1 - t ;

			switch( ease )
			{
				case null :
				case "" :
				case "Linear" :		return t ;
				case "InQuad" :		return t * t ;
				case "OutQuad" :	return 1 - rest * rest ;
				case "InOutQuad" :	return t < 0.5f ? 2 * t * t : 1 - 2 * rest * rest ;
				case "InOutCubic" :	return t < 0.5f ? 4 * t * t * t : 1 - 4 * rest * rest * rest ;
				case "OutBack" :	return 1 - 2.70158f * rest * rest * rest + 1.70158f * rest * rest ;
				case "OutBounce" :	return EvaluateBounce( t * 2.75f ) ;
				default :			throw new NotSupportedException( $"対応していない Ease です: {ease}" ) ;
			}
		}

		/// <summary>4 回弾む。t は 0～2.75 で、1、2、2.5 で着地する。</summary>
		private static float EvaluateBounce( float t )
		{
			( float center, float height ) = t < 1 ? ( 0, 0 ) : t < 2 ? ( 1.5f, 0.75f ) : t < 2.5f ? ( 2.25f, 0.9375f ) : ( 2.625f, 0.984375f ) ;
			return ( t - center ) * ( t - center ) + height ;
		}
	}
}
